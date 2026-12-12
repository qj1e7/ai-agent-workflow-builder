"""ADR 0055, amended 6 Dec 2026 ("what counts as no write"), end to end: a version whose only step
after its Ask an Approver step is an HTTP Request is graded as no write in practice, yet every live
guard still holds, and the risk note goes wherever the version goes.

Tests 8 and 15 of the amendment. Since 12 Dec 2026 a fix is proven once every case passed and a
case reached the blocks it changed and the failed part. No case reaches the Ask here, but the Ask
is neither, so the risk the amendment accepted stays as it was. The rule's own tests are in
test_known_writes.py."""

from typing import Any

import pytest

from platform_api.builder.deploys import AskedWrite, Deploy
from platform_api.builder.fix_parts import FixLayouts
from platform_api.builder.fixes import UNPROVEN
from platform_api.db import Database
from platform_api.monitoring import FixProposedData
from platform_api.orchestration import CauseFound, WorkflowPlan
from platform_api.orchestration.simulations import Simulation
from tests.conftest import PostgresUrls
from tests.invariants.test_known_writes import CONDITION
from tests.test_block_errors import expression_stop
from tests.test_deploys import record, turned_off
from tests.test_drafted_layout import ZONE, block, setting, wire
from tests.test_drafted_refinements import failing
from tests.test_drafted_refinements import lab_of as refine_lab_of
from tests.test_drafted_workflows import WORDS, Facts, Lab, N8n, drafted, lab
from tests.test_fix_approval import FixLab, fix_lab
from tests.test_simulations import Stack

__all__ = ["fix_lab", "lab"]

IF_TYPE = "n8n-nodes-base.if"
WORDS_IN = {"words": WORDS}

pytestmark = pytest.mark.anyio

STEP = "Send to API"
ASK = "Ask for a yes"
WRITE = "Make the approved changes"
NOTE = "Practice doesn’t check that “Send to API” waits for approval."
REMOVE_USERS = "https://hr.example.com/users/remove"


def a_write_after_the_ask() -> WorkflowPlan:
    """The same shape with Make the approved changes, a known write step, in place of the HTTP
    Request."""
    plan = http_after_the_ask().model_dump(mode="json")
    write = block(WRITE, "CUSTOM.wabMakeApprovedChanges", 1)
    plan["blocks"] = [write if b["name"] == STEP else b for b in plan["blocks"]]
    for w in plan["wires"]:
        w["to_block"] = WRITE if w["to_block"] == STEP else w["to_block"]
    return WorkflowPlan.model_validate(plan)


def http_after_the_ask(other_branch_reaches: bool = False) -> WorkflowPlan:
    """The amendment's Risks shape: a read, an IF named "Is it new", an Ask an Approver step and,
    after its Yes exit, an HTTP Request that sends a POST. With `other_branch_reaches`, the IF's
    other branch leads to the HTTP Request too, so some path skips the Ask."""
    wires = [
        wire("Every Monday", "Read new releases"),
        wire("Read new releases", "Is it new"),
        wire("Is it new", "Ask for a yes"),
        wire("Ask for a yes", STEP, "Yes", 1),
    ]
    if other_branch_reaches:
        wires.append(wire("Is it new", STEP, "main", 1))
    return WorkflowPlan.model_validate(
        {
            "name": "Remove leavers",
            "blocks": [
                block("Every Monday", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
                block(
                    "Read new releases",
                    "CUSTOM.wabRead",
                    1,
                    source="github_releases",
                    place="<<repository>>",
                ),
                block("Is it new", "n8n-nodes-base.if", 2.2, conditions=CONDITION, options={}),
                block("Ask for a yes", "CUSTOM.wabAskForYes", 1),
                block(
                    STEP,
                    "n8n-nodes-base.httpRequest",
                    4.2,
                    method="POST",
                    url=REMOVE_USERS,
                    options={},
                ),
            ],
            "wires": wires,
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


async def writes(lab: Lab, view: dict[str, Any]) -> tuple[AskedWrite, ...]:
    """Each write the deploy record names, with whether a step asks before it on each run."""
    await lab.work()
    deploy = await record(lab, view["drafted_id"])
    assert deploy.described is not None
    return deploy.described.writes


async def findings_live(lab: Lab) -> list[tuple[str, list[str]]]:
    async with lab.db.connection("builder") as conn:
        rows = await (
            await conn.execute("SELECT grade, findings FROM builder.use_case_versions")
        ).fetchall()
    return [(row["grade"], row["findings"]) for row in rows]


async def test_15_with_the_approval_switch_off_the_note_still_goes_live_with_the_version(
    postgres: PostgresUrls, lab: Lab
):
    """Nobody reads the page with the switch off, so the note is kept with the version the deploy
    record names, as each risk note is (the deploy record itself keeps no risk notes)."""
    await turned_off(lab)
    lab.drafter.answers = [drafted(http_after_the_ask())]
    view = await lab.mine((await lab.start(user="alice"))["drafted_id"])
    assert NOTE in [f["what"] for f in view["report"]["flags"] if f["clears"] == "note"]

    after = await lab.deployed(view, user="alice")

    assert (after["state"], after["deploy"]["state"], after["deploy"]["approval"]) == (
        "deployed",
        "on",
        "off",
    )
    [(grade, findings)] = await findings_live(lab)
    assert grade == "can_run" and NOTE in findings
    assert [(w.block, w.asked) for w in await writes(lab, view)] == [(STEP, True)]


async def test_8_a_draft_whose_other_branch_reaches_the_http_request_waits_for_a_non_party(
    postgres: PostgresUrls, lab: Lab
):
    """Deploy to live with the switch on waits for an Approver who is not a party, and the deploy
    record names the HTTP Request as not asked when the IF's other branch reaches it."""
    lab.drafter.answers = [drafted(http_after_the_ask(other_branch_reaches=True))]
    view = await lab.mine((await lab.start(user="alice"))["drafted_id"])

    pressed = await lab.deploy(view["drafted_id"], view["revision"], user="carol")

    assert pressed.status_code == 200, pressed.text
    waiting: dict[str, Any] = pressed.json()
    assert (waiting["state"], waiting["deploy"]["approval"]) == ("waiting", "asked")
    assert waiting["why_not_deploy"] == (
        "Waiting for an Approver. You sent it, and only an Approver can decide it."
    )
    assert [(w.block, w.asked) for w in await writes(lab, view)] == [(STEP, False)]


IF = "Is it new"
AROUND = {
    "failed_part": [IF],
    "system": None,
    "failure_kind": "changed_field",
    "detail": "new",
}
"""The coordinator's cause: the condition of "Is it new" is what to change."""


def steered(plan: WorkflowPlan) -> WorkflowPlan:
    """The amendment's Risks shape: Fix it for me sets the IF's condition to false, so every run
    takes the IF's other branch. The runtime's scope check allows it written out, as here, and
    refuses `={{ false }}` as an expression it can't check."""
    blocks = []
    for b in plan.blocks:
        if b.name == IF:
            [condition] = b.parameters["conditions"]["conditions"]
            conditions = {
                **b.parameters["conditions"],
                "conditions": [{**condition, "leftValue": "false"}],
            }
            b = b.model_copy(update={"parameters": {**b.parameters, "conditions": conditions}})
        blocks.append(b)
    return plan.model_copy(update={"blocks": blocks})


async def practised(plan: WorkflowPlan) -> dict[str, dict[str, Any]]:
    """The plan laid out as a fix's is, run on practice systems in Normal run and An Approver
    says no, and graded by the grader itself, as the results platform-api keeps."""
    results = await in_practice(plan)
    assert [(name, r["verdict"]) for name, r in results.items()] == [
        ("happy_path", "passed"),
        ("approver_says_no", "passed"),
        ("replay_the_stop", "passed"),
    ], "the accepted risk: practice passes a run that skips the Ask"
    assert all(ASK not in r["ran"] for r in results.values())
    return results


async def in_practice(plan: WorkflowPlan) -> dict[str, dict[str, Any]]:
    laid = await FixLayouts(Facts(), N8n(), "https://portal.example", ZONE).laid("f", plan, None)
    assert laid is not None
    cases = [
        {"kind": "happy_path", "name": "happy_path"},
        {"kind": "approver_says_no", "name": "approver_says_no"},
        {"kind": "happy_path", "name": "replay_the_stop"},
    ]
    done = await Stack().simulate(dict(laid.document), cases)
    assert isinstance(done, Simulation), done
    missed = list(done.coverage.not_reached)
    assert ASK in missed, "no case reaches the Ask"
    return {
        r.name: {
            "kind": r.kind,
            "verdict": r.verdict,
            "step": None,
            "why": None,
            "ran": list(r.ran),
            "not_reached": missed,
        }
        for r in done.results
    }


def notes_on(report: dict[str, Any]) -> list[str]:
    return [f["what"] for f in report["flags"] if f["clears"] == "note"]


async def test_8_a_fix_that_steers_every_run_around_the_ask_is_stored_proposed_and_noted(
    fix_lab: FixLab,
):
    fix_lab.lab.drafter.answers = [drafted(http_after_the_ask(other_branch_reaches=True))]
    use_case_id = await fix_lab.set_up()
    fix_lab.records.stopped_at = IF
    await fix_lab.stop(use_case_id, failed=await expression_stop({"name": IF, "type": IF_TYPE}))
    fix_id = (await fix_lab.ask())["fix_id"]
    plan = steered(fix_lab.stopped())
    await fix_lab.fixes.simulated_on(fix_id, plan, await practised(plan))

    stored = await fix_lab.internal(
        "/revisions", {"version": plan.model_dump(mode="json"), "cause": AROUND}
    )
    assert stored.status_code == 200, stored.text
    proposed = await fix_lab.propose(**stored.json())
    assert proposed.json() == {"refused": None}, proposed.text
    pressed = await fix_lab.deploy(fix_id)

    assert pressed.status_code == 202, pressed.text
    assert pressed.json()["state"] == "waiting"
    state = await fix_lab.lab.approvals.latest(fix_id)
    assert state is not None and state.request.parties == {"alice", "carol"}
    page = await fix_lab.page(pressed.json()["approval_id"])
    assert NOTE in notes_on(page["report"])
    assert page["you_can_decide"] is True
    asker = await fix_lab.page(pressed.json()["approval_id"], user="alice")
    assert asker["you_can_decide"] is False
    approved = await fix_lab.decide(pressed.json()["approval_id"], "bob")
    assert approved.status_code == 201, approved.text
    await fix_lab.work()
    [deploy] = [d for d in await deploys_of(fix_lab) if d.subject_id == fix_id]
    assert deploy.described is not None
    assert [(w.block, w.asked) for w in deploy.described.writes] == [(STEP, False)]


async def test_8_a_fix_that_steers_every_run_around_the_ask_before_a_known_write_is_refused(
    fix_lab: FixLab,
):
    """The same steer before Make the approved changes, a known write step: the cases that
    expect the Ask fail, so the fix is never stored, under the proof rule of 12 Dec 2026 as
    before it."""
    fix_lab.lab.drafter.answers = [drafted(a_write_after_the_ask())]
    use_case_id = await fix_lab.set_up()
    fix_lab.records.stopped_at = IF
    await fix_lab.stop(use_case_id, failed=await expression_stop({"name": IF, "type": IF_TYPE}))
    fix_id = (await fix_lab.ask())["fix_id"]
    plan = steered(fix_lab.stopped())
    practice = await in_practice(plan)
    assert {name: r["verdict"] for name, r in practice.items()} == {
        "happy_path": "failed",
        "approver_says_no": "failed",
        "replay_the_stop": "failed",
    }
    await fix_lab.fixes.simulated_on(fix_id, plan, practice)

    stored = await fix_lab.internal(
        "/revisions", {"version": plan.model_dump(mode="json"), "cause": AROUND}
    )

    assert stored.status_code == 409, stored.text
    assert stored.json()["detail"] == UNPROVEN


async def deploys_of(fix_lab: FixLab) -> list[Deploy]:
    async with fix_lab.db.connection("builder") as conn:
        rows = await (await conn.execute("SELECT deploy_id FROM builder.deploys")).fetchall()
    found = [await fix_lab.deploys.get(row["deploy_id"]) for row in rows]
    return [d for d in found if d is not None]


async def test_8_a_refinement_that_steers_every_run_around_the_ask_is_kept_and_noted(
    postgres: PostgresUrls, db: Database
):
    async for refine in refine_lab_of(db, [failing(stopped_at=IF)]):
        drafter = refine.bench.drafted._drafting  # pyright: ignore[reportPrivateUsage]
        drafter.answers = [drafted(http_after_the_ask())]  # type: ignore[attr-defined]
        made = await refine.bench.call("alice", "POST", "/api/v1/drafted-workflows", WORDS_IN)
        assert made.status_code == 202, made.text
        await refine.bench.drafted.settle()
        view = await refine.bench.read(made.json()["drafted_id"], "alice")
        await refine.refine(view)
        fix_id = refine.runtime.started[0].request.fix_id
        original = await refine.plan(view)
        better = steered(original)
        await refine.simulated(fix_id, original, happy_path="passed", odd_data=f"failed:{IF}")
        await refine.refinements.simulated_on(fix_id, better, await practised(better))
        cause = CauseFound(failed_part=[IF], system=None, failure_kind="unknown", detail=None)

        kept = await refine.refinements.store(view["drafted_id"], fix_id, better, cause)

        assert kept.version == view["revision"] + 1
        proposal = FixProposedData(fix_id=fix_id, version=kept.version, digest=kept.digest)
        assert await refine.refinements.note(view["drafted_id"], fix_id, proposal) is None
        await refine.bench.drafted.settle()
        card = await refine.bench.read(view["drafted_id"], "alice")
        assert (card["revision"], card["made_by"]) == (kept.version, "refined")
        assert NOTE in notes_on(card["report"])
