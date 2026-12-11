"""Fix it for me when a change's practice cases fail (ADR 0055, amended 9 Dec 2026, I4), in
platform-api with the agent runtime faked. Carol changed the live release check through a sandbox
copy and pressed Done. Its candidate was tried on practice systems and a case failed at the
ticket. Fix it for me shows beside the failures, starts from the change's own candidate, and a
fix that every case passed becomes the change's next read-back, checked again. It goes live only
through Deploy to live, and who asked for the fix never approves it."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest

from platform_api.builder import change_refinements
from platform_api.builder.change_refinements import (
    CANT_FIX,
    FIXING,
    NOT_HELD_SAID,
    NOT_STARTED_SAID,
    OFFERED,
    TRIED,
    ChangeRefinements,
    fixed_said,
)
from platform_api.builder.changes import Changes, candidate_of
from platform_api.builder.drafted_workflows import WHY_NOT
from platform_api.builder.fix_parts import (
    CHANGE_REFINE,
    FIX_TOKEN_HEADER,
    refine_token,
    refine_token_ok,
)
from platform_api.builder.fixes import NotStored
from platform_api.builder.refinements import OUTSIDE, SETTING, UNPROVEN, RefineSettings
from platform_api.builder.simulations import Simulations
from platform_api.db import json
from platform_api.monitoring import FixHandedBackData, FixProposedData, FixRoundData
from platform_api.orchestration import (
    AgentUnavailable,
    CauseFound,
    WorkflowPlan,
    sandbox_form,
    workflow_digest,
)
from platform_api.orchestration.approvals import Refusal
from platform_api.shared import TEAM_TIME_ZONE, Principal
from tests.support import ALICE, BOB, CAROL
from tests.test_drafted_refinements import KEY, Models, Runtime, failing, passing
from tests.test_drafted_simulations import Driver
from tests.test_drafted_workflows import Editors, Rules
from tests.test_fix_after_a_change import document_of
from tests.test_fix_approval import CAUSE, PROPOSE, READ, FixLab, fix_lab, fixed
from tests.test_fix_of_a_change import CHANGE, carols_subject

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab"]


@dataclass
class Lab:
    fix_lab: FixLab
    changes: Changes
    refinements: ChangeRefinements
    simulations: Simulations
    driver: Driver
    runtime: Runtime
    models: Models
    use_case_id: str = ""

    async def view(self, who: Principal = CAROL) -> dict[str, Any]:
        found = await self.changes.view(CHANGE, who)
        return found.model_dump(mode="json")  # type: ignore[union-attr]

    async def checked(self) -> dict[str, Any]:
        """Version 1 is live. Carol changed it through a sandbox copy and pressed Done, and its
        candidate was tried on practice systems."""
        self.use_case_id = await self.fix_lab.set_up()
        base = await document_of(self.fix_lab, self.use_case_id, 1)
        copy = sandbox_form(base)
        carols_subject(copy)
        document = candidate_of(copy, base, {}, self.use_case_id)
        async with self.fix_lab.db.transaction("builder") as uow:
            await uow.conn.execute(
                "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
                " base_digest, opened_by, opened_at, copy_id, document, digest, grade, findings,"
                " read_back_at) VALUES (%s, %s, 'Release check', 1, %s, 'carol', %s, 'copy',"
                " %s, %s, 'can_run', '[]', %s)",
                (
                    CHANGE,
                    self.use_case_id,
                    workflow_digest(base),
                    uow.now,
                    json(document),
                    workflow_digest(document),
                    uow.now,
                ),
            )
            claimed = await self.simulations.claim(uow.conn, document, uow.now)
        await self.simulations.start(claimed)
        await self.simulations.settle()
        return await self.view()

    async def fixed(self) -> dict[str, Any]:
        """Alice asked for the fix, and it went as the coordinator takes it: one round that every
        case passed, the version kept, then handed in. The change is checked again."""
        await self.call_start(ALICE)
        fix_id, plan = await self.fix_id(), fixed(await self.candidate())
        await self.proven(plan)
        data = FixRoundData(fix_id=fix_id, round=1, passed=2, scenarios=2, progress=True)
        assert await self.refinements.note(CHANGE, fix_id, data) is None
        stored = await self.store(plan)
        proposed = FixProposedData(fix_id=fix_id, version=stored.version, digest=stored.digest)
        assert await self.refinements.note(CHANGE, fix_id, proposed) is None
        await self.simulations.settle()
        return await self.view()

    async def reopened(self, document: Any) -> dict[str, Any]:
        """Opened again and Done pressed with no edit: Carol's copy is read back as it was before
        the fix (I15), tried on practice systems as before."""
        async with self.fix_lab.db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.changes SET document = %s, digest = %s, refined_by = NULL"
                " WHERE change_id = %s",
                (json(document), workflow_digest(document), CHANGE),
            )
        return await self.view()

    async def document(self) -> Any:
        async with self.fix_lab.db.connection("builder") as conn:
            row = await (
                await conn.execute(
                    "SELECT document FROM builder.changes WHERE change_id = %s", (CHANGE,)
                )
            ).fetchone()
        assert row is not None
        return row["document"]

    async def changes_start(self, who: Principal) -> Any:
        return await self.refinements.start(CHANGE, who)

    async def call_start(self, who: Principal) -> dict[str, Any]:
        started = await self.changes_start(who)
        return started.model_dump(mode="json")

    async def candidate(self) -> WorkflowPlan:
        ran = await self.fix_lab.lab.drafted.change_plan(CHANGE)
        assert ran is not None
        return ran.plan

    async def fix_id(self) -> str:
        return self.runtime.started[-1].request.fix_id

    async def proven(self, plan: WorkflowPlan) -> None:
        """The coordinator's own simulations here: the candidate failed at the ticket, and the
        plan passed every case."""
        fix_id = await self.fix_id()
        failed = {"kind": "odd_data", "verdict": "failed", "step": PROPOSE}
        passed = {"kind": "odd_data", "verdict": "passed", "step": None}
        await self.refinements.simulated_on(fix_id, await self.candidate(), {"odd_data": failed})
        await self.refinements.simulated_on(fix_id, plan, {"odd_data": passed})

    async def store(self, plan: WorkflowPlan) -> Any:
        return await self.refinements.store(
            CHANGE, await self.fix_id(), plan, CauseFound.model_validate(CAUSE)
        )


@pytest.fixture
async def lab(fix_lab: FixLab) -> AsyncIterator[Lab]:
    driver = Driver(answers=[failing(), passing()])
    simulations = Simulations(fix_lab.db, driver)
    changes = Changes(
        fix_lab.db,
        fix_lab.lab.approvals,
        Editors(),
        None,
        simulations,
        Rules(),
        fix_lab.deploys,
        TEAM_TIME_ZONE.key,
    )
    runtime, models = Runtime(), Models()
    refinements = ChangeRefinements(
        fix_lab.db,
        fix_lab.lab.drafted,
        simulations,
        runtime,
        models,
        RefineSettings(on=True, signing_key=KEY, platform_url="http://platform-api:8000"),
    )
    refinements.serve(changes)
    changes.serve_refinements(refinements)
    fix_lab.lab.drafted.serve_side(changes)
    app = fix_lab.lab.client._transport.app  # type: ignore[attr-defined]  # pyright: ignore[reportPrivateUsage, reportAttributeAccessIssue, reportUnknownMemberType]
    app.state.changes = changes
    app.state.change_refinements = refinements
    yield Lab(fix_lab, changes, refinements, simulations, driver, runtime, models)


# Test 1: when it is offered


async def test_a_checked_change_with_a_failed_case_offers_fix_it_for_me_to_an_operator(lab: Lab):
    change = await lab.checked()

    assert change["state"] == "checked"
    assert change["simulation"]["passed"] < change["simulation"]["tried"]
    assert change["refinement"] == {
        "state": "offered",
        "said": OFFERED,
        "rounds": [],
        "revision": None,
        "ends_by": None,
        "can_start": True,
    }
    assert change["can_deploy"], "Deploy to live stays, as it did"
    assert (await lab.view(BOB))["refinement"] is None, "an Approver never starts a fix"


async def test_nothing_is_offered_once_every_case_passed(lab: Lab):
    lab.driver.answers = [passing()]
    change = await lab.checked()
    assert change["refinement"] is None


async def test_nothing_is_offered_without_a_model(lab: Lab):
    lab.models.connected = False
    assert (await lab.checked())["refinement"] is None


async def test_nothing_is_offered_once_it_is_sent_for_approval(lab: Lab):
    await lab.checked()
    pressed = await lab.changes.deploy(CHANGE, CAROL)
    assert getattr(pressed, "state", None) == "sent"
    assert (await lab.view())["refinement"] is None


# Test 2: it starts from the candidate and becomes the change's next read-back


async def test_the_fix_starts_from_the_change_s_candidate_with_the_failed_case(lab: Lab):
    await lab.checked()

    started = await lab.call_start(ALICE)

    assert started["refinement"]["state"] == "refining"
    [asked] = lab.runtime.started
    assert asked.drafted_id == CHANGE
    assert asked.request.version == await lab.candidate(), "the version the cases ran"
    assert [(c.kind, c.step) for c in asked.request.failed] == [("odd_data", PROPOSE)]
    assert refine_token_ok(
        KEY, CHANGE, asked.request.fix_id, asked.token, datetime.now(UTC), CHANGE_REFINE
    )
    assert not refine_token_ok(KEY, CHANGE, asked.request.fix_id, asked.token, datetime.now(UTC))


async def test_a_proven_fix_replaces_the_candidate_and_is_checked_again(lab: Lab):
    before = await lab.checked()

    after = await lab.fixed()

    assert after["state"] == "checked"
    assert after["simulation"]["passed"] == after["simulation"]["tried"], "tried again, all pass"
    assert after["refinement"]["state"] == "refined"
    assert after["refinement"]["said"] == fixed_said(1)
    assert after["refinement"]["rounds"] == [{"round": 1, "passed": 2, "scenarios": 2}]
    assert after["changes"], "it lists what differs from the version in use"
    assert before["changes"]
    async with lab.fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT refined_by FROM builder.changes WHERE change_id = %s", (CHANGE,)
            )
        ).fetchone()
    assert row is not None and row["refined_by"] == "alice"
    assert (await lab.candidate()) != before and lab.driver.versions[-1] == await lab.document()
    again = await lab.changes_start(ALICE)
    assert getattr(again, "words", None) == TRIED, "each candidate is fixed once"


async def test_a_fix_lost_by_opening_the_change_again_isn_t_called_fixed_and_can_be_asked_again(
    lab: Lab,
):
    """Carol opens the fixed change again and presses Done with no edit. Her copy never had the
    fix (I15), so its case fails again: the panel may not say Fixed above it."""
    await lab.checked()
    unfixed = await lab.document()
    await lab.fixed()

    back = await lab.reopened(unfixed)

    assert back["simulation"]["passed"] < back["simulation"]["tried"]
    assert (back["refinement"]["state"], back["refinement"]["said"]) == ("offered", OFFERED)
    again = await lab.call_start(CAROL)
    assert again["refinement"]["state"] == "refining"
    assert len(lab.runtime.started) == 2


async def test_a_fix_that_fails_its_next_check_isn_t_called_fixed(lab: Lab):
    """The fixed version is tried again, and an agent may answer otherwise the second time."""
    lab.driver.answers = [failing(), failing()]
    await lab.checked()

    after = await lab.fixed()

    assert after["simulation"]["passed"] < after["simulation"]["tried"]
    assert after["refinement"]["said"] == NOT_HELD_SAID
    assert not after["refinement"]["can_start"]


async def test_a_fix_the_ai_service_never_started_can_be_asked_again(lab: Lab):
    await lab.checked()
    lab.runtime.answer = AgentUnavailable("down")

    first = await lab.call_start(ALICE)

    assert first["refinement"]["state"] == "offered"
    assert first["refinement"]["said"] == NOT_STARTED_SAID
    assert first["refinement"]["can_start"]
    lab.runtime.answer = None
    assert (await lab.call_start(ALICE))["refinement"]["state"] == "refining"


async def test_a_fix_that_gave_up_says_why_and_isn_t_offered_again(lab: Lab):
    await lab.checked()
    await lab.call_start(ALICE)
    fix_id = await lab.fix_id()
    data = FixHandedBackData(fix_id=fix_id, why="no_progress")
    assert await lab.refinements.note(CHANGE, fix_id, data) is None

    after = await lab.view()

    assert after["refinement"]["said"] == (
        "I couldn’t fix it. A change didn’t make more cases pass or get further."
    )
    assert not after["refinement"]["can_start"]
    again = await lab.changes_start(ALICE)
    assert getattr(again, "words", None) == TRIED


async def test_one_fix_of_a_change_at_a_time(lab: Lab):
    """A fix goes on while its change was opened again and read back as another version."""
    await lab.checked()
    await lab.call_start(ALICE)
    under_way = await lab.changes_start(CAROL)
    assert getattr(under_way, "words", None) == FIXING
    other = await lab.document()
    [ticket] = [n for n in other["nodes"] if n["name"] == PROPOSE]
    ticket["parameters"]["subject"] = "={{ 'Again ' + $json.id }}"
    lab.driver.answers = [failing()]
    async with lab.fix_lab.db.transaction("builder") as uow:
        claimed = await lab.simulations.claim(uow.conn, other, uow.now)
    await lab.simulations.start(claimed)
    await lab.simulations.settle()

    back = await lab.reopened(other)

    assert back["refinement"] is None, "no button that would only refuse"
    refused = await lab.changes_start(CAROL)
    assert getattr(refused, "words", None) == FIXING
    fix_id = await lab.fix_id()
    over = FixHandedBackData(fix_id=fix_id, why="gave_up")
    assert await lab.refinements.note(CHANGE, fix_id, over) is None
    assert (await lab.view())["refinement"]["said"] == OFFERED


async def test_a_change_its_plan_can_t_hold_offers_nothing(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    async def no_plan(change_id: str) -> None:
        return None

    monkeypatch.setattr(lab.fix_lab.lab.drafted, "change_plan", no_plan)
    assert (await lab.checked())["refinement"] is None
    refused = await lab.changes_start(ALICE)
    assert getattr(refused, "words", None) == CANT_FIX


async def test_a_fix_and_the_change_that_holds_it_are_kept_together_or_not_at_all(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    await lab.checked()
    before = await lab.document()
    await lab.call_start(ALICE)
    plan = fixed(await lab.candidate())
    await lab.proven(plan)

    async def down(*_: Any) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(change_refinements, "_kept", down)
    with pytest.raises(RuntimeError):
        await lab.store(plan)

    assert await lab.document() == before, "no fixed candidate without its fix's record"


async def test_a_fix_that_changes_another_block_keeps_nothing(lab: Lab):
    await lab.checked()
    await lab.call_start(ALICE)
    plan = fixed(await lab.candidate())
    wider = plan.model_copy(
        update={
            "blocks": [
                b.model_copy(update={"parameters": {**b.parameters, "note": "also"}})
                if b.name == READ
                else b
                for b in plan.blocks
            ]
        }
    )
    await lab.proven(wider)

    with pytest.raises(NotStored) as refused:
        await lab.store(wider)

    assert refused.value.words == OUTSIDE
    assert (await lab.view())["refinement"]["state"] == "refining", "the candidate stays"


async def test_a_fix_that_changes_a_setting_keeps_nothing(lab: Lab):
    await lab.checked()
    await lab.call_start(ALICE)
    plan = fixed(await lab.candidate())
    [first, *rest] = plan.settings
    other = plan.model_copy(
        update={"settings": [first.model_copy(update={"value": "other/repo"}), *rest]}
    )
    await lab.proven(other)

    with pytest.raises(NotStored) as refused:
        await lab.store(other)

    assert refused.value.words == SETTING


async def test_a_fix_no_simulation_here_passed_keeps_nothing(lab: Lab):
    await lab.checked()
    await lab.call_start(ALICE)

    with pytest.raises(NotStored) as refused:
        await lab.store(fixed(await lab.candidate()))

    assert refused.value.words == UNPROVEN


# Test 3: it goes live only through Deploy to live, and the asker is a party


async def test_the_fixed_change_still_asks_an_approver_who_didn_t_ask_for_the_fix(lab: Lab):
    """Alice is an Approver too, and she asked for the fix, so her yes is refused."""
    await lab.checked()
    await lab.fixed()

    pressed = await lab.changes.deploy(CHANGE, CAROL)

    assert getattr(pressed, "state", None) == "sent", "it waits for an Approver"
    deploy = await lab.fix_lab.deploys.of_subject(CHANGE)
    assert deploy is not None
    ask = await lab.changes.ask(deploy)
    assert getattr(ask, "parties", None) == frozenset({"carol", "alice"})
    approval_id = deploy.approval_id
    assert approval_id is not None
    page = await lab.fix_lab.page(approval_id, user="alice")
    assert (page["you_can_decide"], page["why_not"]) == (False, WHY_NOT[Refusal.OWN_WORK])
    own = await lab.fix_lab.decide(approval_id, "alice")
    assert (own.status_code, own.json()) == (403, {"detail": WHY_NOT[Refusal.OWN_WORK]})
    bobs = await lab.fix_lab.decide(approval_id, "bob")
    assert bobs.status_code == 201, bobs.text


# Test 4: nothing is written or posted


async def test_a_fix_writes_nothing_and_posts_nothing(lab: Lab):
    await lab.checked()
    n8n, channel = lab.fix_lab.lab.n8n, lab.fix_lab.lab.channel
    sent, posted = len(n8n.sent), len(channel.posted)
    await lab.call_start(ALICE)
    plan = fixed(await lab.candidate())
    await lab.proven(plan)
    await lab.store(plan)
    await lab.simulations.settle()

    assert (len(n8n.sent), len(channel.posted)) == (sent, posted)


# The routes


async def test_only_a_change_refinement_s_token_opens_its_routes(lab: Lab):
    await lab.checked()
    await lab.call_start(ALICE)
    [asked] = lab.runtime.started
    fix_id = asked.request.fix_id
    path = f"/internal/v1/changes/{CHANGE}/refinements/{fix_id}/events"
    body = {
        "kind": "fix_round",
        "data": {"fix_id": fix_id, "round": 1, "passed": 0, "scenarios": 2, "progress": True},
    }
    client = lab.fix_lab.lab.client
    drafted_kind = refine_token(KEY, CHANGE, fix_id, asked.request.ends_by)

    refused = await client.post(path, json=body, headers={FIX_TOKEN_HEADER: drafted_kind})
    kept = await client.post(path, json=body, headers={FIX_TOKEN_HEADER: asked.token})

    assert refused.status_code == 401
    assert (kept.status_code, kept.json()) == (200, {"refused": None}), kept.text
    assert (await lab.view())["refinement"]["rounds"] == [{"round": 1, "passed": 0, "scenarios": 2}]


async def test_the_public_route_starts_it_for_an_operator_only(lab: Lab):
    await lab.checked()
    path = f"/api/v1/changes/{CHANGE}/refinements"

    bob = await lab.fix_lab.call("bob", "POST", path)
    carol = await lab.fix_lab.call("carol", "POST", path)

    assert bob.status_code == 403
    assert (carol.status_code, carol.json()["refinement"]["state"]) == (200, "refining")
