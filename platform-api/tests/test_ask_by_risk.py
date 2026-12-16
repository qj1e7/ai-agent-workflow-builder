"""Ask by risk (ADR 0070): a version that only reads and reports goes live without an Approver,
and nothing else does. Carol makes and sends each draft here unless a test says otherwise, so she
is its party. Bob or Alice could approve it."""

from collections.abc import Mapping
from typing import Any

import pytest

from platform_api.builder.deploys import (
    AGAIN,
    TELL_NONE,
    Deploy,
    Deploys,
    HeldNow,
    Pressing,
    SystemPlace,
    approvers_for,
    how_live,
)
from platform_api.builder.versions import run_digest
from platform_api.orchestration import (
    EVERY_TIME,
    Above,
    ApprovalChoice,
    DeployAsk,
    RiskLevel,
    WorkflowPlan,
)
from platform_api.orchestration.people_store import People
from platform_api.shared import ApprovalId, Digest, UserId
from tests.support import ALICE, CAROL, ask_by_risk
from tests.test_deploys import record, turned_off
from tests.test_drafted_layout import block, laid, release_check, setting, wire
from tests.test_drafted_workflows import HELD, WORDS, Lab, Rules, drafted, lab
from tests.test_fix_keeps_the_number import numbered
from tests.test_two_approvers import deletes, seen

pytestmark = pytest.mark.anyio

__all__ = ["lab"]

FLOW = "flow:5f0c"
OTHER_FLOW = "flow:77aa"
TELL = "Tell the team"


def reads_and_tells() -> WorkflowPlan:
    """GitHub's releases read every Monday, then told to the team's own channel."""
    return WorkflowPlan.model_validate(
        {
            "name": "Release news",
            "blocks": [
                block("Every Monday", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
                block(
                    "Read new releases",
                    "CUSTOM.wabRead",
                    1,
                    source="github_releases",
                    place="<<repository>>",
                ),
                block(TELL, "CUSTOM.wabTell", 1, where="channel", what="result"),
            ],
            "wires": [wire("Every Monday", "Read new releases"), wire("Read new releases", TELL)],
            "settings": [
                setting("run_time", "run_time", "monday 09:00", "Every Monday", "rule"),
                setting(
                    "repository",
                    "repository",
                    "langchain-ai/langgraph",
                    "Read new releases",
                    "place",
                ),
            ],
        }
    )


def connect(lab: Lab, flow: str = FLOW, savers: Mapping[str, str] | None = None) -> None:
    """The Tell flow the platform holds, with who connected each system."""
    assert lab.control is not None and lab.trials is not None
    places = {**HELD, "Teams": SystemPlace("Teams", flow, None)}
    by = {system: UserId(person) for system, person in (savers or {"Teams": "bob"}).items()}
    lab.deploys = Deploys(
        lab.db, lab.approvals, lab.control, People(lab.db), lab.trials, Rules(), HeldNow(places, by)
    )
    lab.drafted.serve_deploys(lab.deploys)


async def by_risk(lab: Lab) -> None:
    assert lab.control is not None
    await ask_by_risk(lab.control)


async def made(
    lab: Lab, plan: WorkflowPlan, user: str = "carol", words: str = WORDS
) -> dict[str, Any]:
    lab.drafter.answers = [drafted(plan)]
    view = await lab.start(user=user, words=words)
    return await seen(lab, view, "carol")


async def press(lab: Lab, view: dict[str, Any], user: str = "carol") -> dict[str, Any]:
    pressed = await lab.deploy(view["drafted_id"], view["revision"], user=user)
    assert pressed.status_code == 200, pressed.text
    return pressed.json()


LEVELS: tuple[RiskLevel, ...] = ("reads_and_reports", "normal", "high")
TABLE: dict[ApprovalChoice, tuple[int, int, int]] = {
    "always_ask": (1, 1, 2),
    "ask_by_risk": (0, 1, 2),
    "off": (0, 0, 0),
}
"""ADR 0070, section 1, as the team lead accepted it."""


@pytest.mark.parametrize("choice", TABLE)
def test_how_many_approvers_is_the_adr_s_table(choice: ApprovalChoice):
    assert tuple(approvers_for(choice, level, again=False) for level in LEVELS) == TABLE[choice]


@pytest.mark.parametrize("choice", TABLE)
def test_deploy_to_live_again_needs_at_least_one_while_approval_is_on(choice: ApprovalChoice):
    again = tuple(approvers_for(choice, level, again=True) for level in LEVELS)
    assert again == ((0, 0, 0) if choice == "off" else (1, 1, 2))


async def test_a_version_that_only_reads_and_reports_goes_live_with_nobody_asked(lab: Lab):
    connect(lab)
    await by_risk(lab)
    view = await made(lab, reads_and_tells())
    assert view["needs"] == {
        "approvers": 0,
        "choice": "ask_by_risk",
        "level": "reads_and_reports",
        "reasons": [],
        "too_few": False,
    }
    assert (view["can_deploy"], view["approval_off"]) == (True, False)

    pressed = await press(lab, view)
    assert pressed["deploy"]["approval"] == "not_needed"
    assert await lab.approvals.waiting() == 0
    await lab.work()

    done = await record(lab, view["drafted_id"])
    assert (done.state, done.approval, done.needs, done.approvers) == ("on", "not_needed", 0, ())
    assert (done.choice, done.risk.level, done.risk.reasons) == (
        "ask_by_risk",
        "reads_and_reports",
        (),
    )
    assert lab.trials is not None and len(lab.trials.runs) == 1, "it is still tested"
    assert lab.deploys is not None
    assert await lab.deploys.steps(done.deploy_id) == [
        ("pressed", "carol"),
        ("approval_not_needed", "carol"),
        ("moved", None),
        ("tested", None),
        ("on", "carol"),
    ]
    async with lab.db.connection("builder") as conn:
        went = (await how_live(conn, [done.use_case_id]))[done.use_case_id]
    assert (went.approval, went.by, went.off_since) == ("not_needed", "carol", None)


async def test_under_always_ask_the_same_version_waits_for_one(lab: Lab):
    connect(lab)
    view = await made(lab, reads_and_tells())
    assert (view["needs"]["approvers"], view["needs"]["level"]) == (1, "reads_and_reports")
    await press(lab, view)
    await lab.work()
    waits = await record(lab, view["drafted_id"])
    assert (waits.state, waits.needs, waits.choice) == ("waiting", 1, "always_ask")
    assert lab.n8n.saved == []


async def test_under_ask_by_risk_a_version_that_writes_waits_for_one_and_says_why(lab: Lab):
    connect(lab)
    await by_risk(lab)
    view = await made(lab, release_check())
    assert (view["needs"]["approvers"], view["needs"]["level"]) == (1, "normal")
    assert view["needs"]["reasons"][0] == {
        "about": "Make the ticket",
        "because": "change",
        "words": "changes something",
    }
    await press(lab, view)
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "waiting"


async def test_under_ask_by_risk_a_version_that_deletes_still_waits_for_two(lab: Lab):
    connect(lab)
    await by_risk(lab)
    view = await made(lab, deletes())
    assert (view["needs"]["approvers"], view["needs"]["level"]) == (2, "high")
    await press(lab, view)
    waits = await record(lab, view["drafted_id"])
    assert (waits.state, waits.needs) == ("waiting", 2)


@pytest.mark.parametrize(
    ("flow", "savers", "reason"),
    [
        (TELL_NONE, {"Teams": "bob"}, ("tell_not_connected", None)),
        (FLOW, {"Teams": "carol"}, ("connected_by_a_party", "Teams")),
        (FLOW, {"Teams": "bob", "GitHub": "carol"}, ("connected_by_a_party", "GitHub")),
    ],
    ids=["no-flow", "the-presser-connected-the-flow", "the-presser-connected-a-system"],
)
async def test_one_person_can_t_point_a_report_at_a_place_of_their_own_and_put_it_live_alone(
    lab: Lab, flow: str, savers: dict[str, str], reason: tuple[str, str | None]
):
    connect(lab, flow, savers)
    await by_risk(lab)
    view = await made(lab, reads_and_tells())
    assert (view["needs"]["approvers"], view["needs"]["level"]) == (1, "normal")
    said = view["needs"]["reasons"][0]
    assert (said["because"], said["about"]) == reason
    await press(lab, view)
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "waiting"
    assert lab.n8n.saved == []


async def test_who_made_it_counts_as_well_as_who_presses(lab: Lab):
    """Alice made it and connected the flow, then Carol presses."""
    connect(lab, savers={"Teams": "alice"})
    await by_risk(lab)
    view = await made(lab, reads_and_tells(), user="alice")
    assert view["needs"]["approvers"] == 1
    await press(lab, view, user="carol")
    assert (await record(lab, view["drafted_id"])).state == "waiting"


async def test_a_press_from_a_page_that_showed_no_approver_asks_one_when_it_needs_one_now(
    lab: Lab,
):
    """ADR 0070, section 4: the level and the choice are read again at the press."""
    connect(lab)
    await by_risk(lab)
    view = await made(lab, reads_and_tells())
    assert view["needs"]["approvers"] == 0
    assert lab.control is not None
    await lab.control.always_ask(ALICE)

    pressed = await press(lab, view)

    assert pressed["deploy"]["state"] == "waiting"
    await lab.work()
    assert lab.n8n.saved == []


async def test_a_press_made_just_before_always_ask_doesn_t_slip_through(lab: Lab):
    connect(lab)
    await by_risk(lab)
    view = await made(lab, reads_and_tells())
    await press(lab, view)
    assert lab.control is not None
    await lab.control.always_ask(ALICE)
    await lab.work()

    waits = await record(lab, view["drafted_id"])
    assert (waits.state, waits.approval, waits.needs, waits.choice) == (
        "waiting",
        "asked",
        1,
        "always_ask",
    )
    assert lab.n8n.saved == [], "nothing moved"
    assert waits.approval_id is not None
    assert (await lab.approve(ApprovalId(waits.approval_id), "bob")).status_code == 201
    await lab.work()
    done = await record(lab, view["drafted_id"])
    assert (done.state, done.approved_by) == ("on", "bob")


async def test_a_flow_the_presser_connects_right_after_the_press_stops_the_move(lab: Lab):
    """The level is worked out once more before the version moves, with who connected what then."""
    connect(lab)
    await by_risk(lab)
    view = await made(lab, reads_and_tells())
    await press(lab, view)
    connect(lab, OTHER_FLOW, {"Teams": "carol"})
    await lab.work()

    waits = await record(lab, view["drafted_id"])
    assert (waits.state, waits.needs, waits.risk.level) == ("waiting", 1, "normal")
    assert [r.because for r in waits.risk.reasons] == ["connected_by_a_party"]
    assert lab.n8n.saved == []


async def test_a_request_keeps_its_number_until_someone_presses_again(lab: Lab):
    """ADR 0070, section 4: if fewer are needed, the request keeps the number it was sent with.
    A new press goes at once, and takes the request with it."""
    connect(lab)
    view = await made(lab, reads_and_tells())
    await press(lab, view)
    await by_risk(lab)
    await lab.work()
    assert (await record(lab, view["drafted_id"])).state == "waiting"
    shown = await seen(lab, view, "carol")
    assert (shown["state"], shown["can_deploy"], shown["needs"]["approvers"]) == (
        "waiting",
        True,
        0,
    )

    await press(lab, view)
    await lab.work()

    done = await record(lab, view["drafted_id"])
    assert (done.state, done.approval) == ("on", "not_needed")
    assert await lab.approvals.waiting() == 0


async def test_a_request_for_a_version_that_writes_is_never_dropped_by_a_press(lab: Lab):
    connect(lab)
    view = await made(lab, release_check())
    await press(lab, view)
    before = await record(lab, view["drafted_id"])
    await by_risk(lab)
    refused = await lab.deploy(view["drafted_id"], view["revision"])
    assert refused.status_code == 409, refused.text
    after = await record(lab, view["drafted_id"])
    assert (after.deploy_id, after.state) == (before.deploy_id, "waiting")


async def test_with_approval_off_the_record_keeps_the_level_too(lab: Lab):
    connect(lab)
    await turned_off(lab)
    view = await made(lab, reads_and_tells())
    await press(lab, view)
    await lab.work()
    done = await record(lab, view["drafted_id"])
    assert (done.state, done.approval, done.choice, done.risk.level) == (
        "on",
        "off",
        "off",
        "reads_and_reports",
    )


@pytest.mark.parametrize("number", [20, None])
async def test_safety_approval_off_never_turns_off_an_ask_an_approver_step(
    lab: Lab, number: int | None
):
    """ADR 0070, section 5: the version goes live with nobody asked, and its record still says
    when each run asks at the step, which is all a run reads there."""
    connect(lab)
    await turned_off(lab)
    words = WORDS if number is None else f"{WORDS}, and ask an Approver only above {number} records"
    view = await made(lab, numbered(number, release_check()), words=words)
    if number is not None:
        view = await lab.answer(view, view["question"], "carol", choice=str(number))
    await press(lab, view)
    await lab.work()

    done = await record(lab, view["drafted_id"])

    assert (done.state, done.approval) == ("on", "off")
    assert done.described is not None
    [step] = done.described.asks.values()
    assert (step.approvers, step.when) == (1, EVERY_TIME if number is None else Above(number))


async def test_deploy_to_live_again_asks_one_even_for_a_version_that_only_reads(lab: Lab):
    """ADR 0070, section 4: a system or the Tell flow moved, so somebody else looks at the new
    place."""
    connect(lab)
    await by_risk(lab)
    assert lab.deploys is not None
    document = laid(reads_and_tells())
    ask = DeployAsk(
        drafted_id=f"{AGAIN}uc_1",
        revision=1,
        digest=Digest(run_digest(document)),
        name="Release news",
        in_short="Teams moved.",
        parties=frozenset({CAROL.user_id}),
        sent_by=CAROL.user_id,
    )
    pressing = Pressing("uc_1", ask.drafted_id, 1, ask.digest, ask, document)

    pressed = await lab.deploys.press(pressing, CAROL)

    assert isinstance(pressed, Deploy)
    assert (pressed.state, pressed.needs, pressed.choice) == ("waiting", 1, "ask_by_risk")
    assert pressed.risk is not None and pressed.risk.level == "reads_and_reports"
