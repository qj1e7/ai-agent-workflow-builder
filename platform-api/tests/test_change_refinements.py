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

from platform_api.builder.change_refinements import (
    FIX_OFF,
    FIXED_ONCE,
    FIXING_NOW,
    NO_MODEL_FIX,
    NOT_HELD_SAID,
    NOT_STARTED,
    OFFERED,
    TRIED_ONCE,
    ChangeRefinements,
    fixed_said,
)
from platform_api.builder.changes import FIXING_SAID, Changes, candidate_of
from platform_api.builder.fix_parts import (
    CHANGE_REFINE,
    FIX_TOKEN_HEADER,
    refine_token,
    refine_token_ok,
)
from platform_api.builder.fixes import NotStored
from platform_api.builder.refinements import (
    ENDED,
    NO_BLOCK_NAMED,
    OTHERWISE,
    OUTSIDE,
    SETTING,
    UNPROVEN,
    RefineSettings,
)
from platform_api.builder.simulations import Simulations
from platform_api.db import json
from platform_api.monitoring import FixHandedBackData, FixHandoffData, FixRoundData
from platform_api.orchestration import CauseFound, WorkflowPlan, sandbox_form, workflow_digest
from platform_api.orchestration.sandbox import copy_owner
from platform_api.shared import TEAM_TIME_ZONE, Principal
from tests.support import ALICE, BOB, CAROL
from tests.test_drafted_refinements import KEY, Models, Runtime, failing, passing
from tests.test_drafted_simulations import Driver, graded_before
from tests.test_drafted_workflows import Editors, Rules, Sandbox
from tests.test_fix_after_a_change import document_of
from tests.test_fix_approval import CAUSE, MOVED_FIELD, PROPOSE, READ, FixLab, fix_lab
from tests.test_fix_approval import fixed as fixed_plan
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
    sandbox: Sandbox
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
        # Carol's copy, as the sandbox n8n holds it once Done took it back.
        self.sandbox.n8n["copy"] = workflow_digest(copy)
        self.sandbox.held["copy"] = copy
        self.sandbox.index[(copy_owner("change", CHANGE), workflow_digest(base))] = "copy"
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
        passed = {
            "kind": "odd_data",
            "verdict": "passed",
            "step": None,
            "ran": [block.name for block in plan.blocks],
            "not_reached": [],
        }
        await self.refinements.simulated_on(fix_id, await self.candidate(), {"odd_data": failed})
        await self.refinements.simulated_on(fix_id, plan, {"odd_data": passed})

    async def store(self, plan: WorkflowPlan) -> Any:
        return await self.refinements.store(
            CHANGE, await self.fix_id(), plan, CauseFound.model_validate(CAUSE)
        )


@pytest.fixture
async def lab(fix_lab: FixLab) -> AsyncIterator[Lab]:
    yield made_on(fix_lab)


def made_on(fix_lab: FixLab) -> Lab:
    """The lab on a fix lab, with the changes and their refinements served on its app."""
    driver = Driver(answers=[failing(), passing()])
    simulations = Simulations(fix_lab.db, driver)
    sandbox = Sandbox()
    changes = Changes(
        fix_lab.db,
        fix_lab.lab.approvals,
        Editors(),
        sandbox,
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
    return Lab(fix_lab, changes, refinements, simulations, driver, runtime, models, sandbox)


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


async def test_where_fix_it_for_me_is_off_the_failed_cases_say_so_in_place_of_the_button(
    lab: Lab,
):
    """Principles 5 and 9: no dead button, and the person is told what the platform can't do."""
    lab.refinements.settings = RefineSettings(on=False, signing_key=KEY, platform_url="x")
    change = await lab.checked()
    assert change["refinement"] == {
        "state": "off",
        "said": "Fix it for me isn’t turned on here.",
        "rounds": [],
        "revision": None,
        "ends_by": None,
        "can_start": False,
    }
    assert (await lab.view(BOB))["refinement"] is None, "an Approver never starts a fix"


async def test_where_fix_it_for_me_is_off_a_change_it_wouldn_t_be_offered_on_says_nothing(
    lab: Lab,
):
    lab.refinements.settings = RefineSettings(on=False, signing_key=KEY, platform_url="x")
    lab.driver.answers = [passing()]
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
    await lab.call_start(ALICE)
    plan = fixed_plan(await lab.candidate())
    await lab.proven(plan)

    stored = await lab.store(plan)
    await lab.simulations.settle()
    after = await lab.view()

    assert stored.version == 2, "numbered as the version it would become"
    assert after["state"] == "checked"
    assert after["simulation"]["passed"] == after["simulation"]["tried"], "tried again, all pass"
    assert after["refinement"]["state"] == "refined"
    assert after["refinement"]["said"] == fixed_said(0)
    assert after["changes"], "it lists what differs from the version in use"
    assert before["changes"]
    async with lab.fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute("SELECT digest FROM builder.changes WHERE change_id = %s", (CHANGE,))
        ).fetchone()
    assert row is not None and row["digest"] == stored.digest.removeprefix("sha256:")
    again = await lab.changes_start(ALICE)
    assert getattr(again, "words", None) == FIXED_ONCE, "each candidate is fixed once"


async def test_a_fix_that_changes_another_block_keeps_nothing(lab: Lab):
    await lab.checked()
    await lab.call_start(ALICE)
    plan = fixed_plan(await lab.candidate())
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
    plan = fixed_plan(await lab.candidate())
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
        await lab.store(fixed_plan(await lab.candidate()))

    assert refused.value.words == UNPROVEN


# Test 3: it goes live only through Deploy to live, and the asker is a party


async def test_the_fixed_change_still_asks_an_approver_and_the_asker_is_a_party(lab: Lab):
    await lab.checked()
    await lab.call_start(ALICE)
    plan = fixed_plan(await lab.candidate())
    await lab.proven(plan)
    await lab.store(plan)
    await lab.simulations.settle()

    pressed = await lab.changes.deploy(CHANGE, CAROL)

    assert getattr(pressed, "state", None) == "sent", "it waits for an Approver"
    deploy = await lab.fix_lab.deploys.of_subject(CHANGE)
    assert deploy is not None
    ask = await lab.changes.ask(deploy)
    assert getattr(ask, "parties", None) == frozenset({"carol", "alice"})


FIXED_LINE = "Fix it for me changed “Propose a ticket”: the title changed."
"""The fixture's fix moves the ticket's title, which may hold what a person typed, so the line
names it and never shows it."""


async def test_the_panel_the_approver_s_page_and_the_card_say_what_fix_it_for_me_changed(
    lab: Lab, caplog: pytest.LogCaptureFixture
):
    """I27: the code's lines from the version in use stay, and one line after them names what
    the fix set, wherever the change is read."""
    caplog.set_level("INFO", logger="platform_api.builder.change_refinements")
    before = await lab.checked()
    await lab.call_start(ALICE)
    plan = fixed_plan(await lab.candidate())
    await lab.proven(plan)
    await lab.store(plan)
    await lab.simulations.settle()

    after = await lab.view()
    assert (before["fixed"], after["fixed"]) == ([], [FIXED_LINE])
    assert FIXED_LINE not in after["changes"], "the code's own lines are as they were"
    assert (await lab.view(BOB))["fixed"] == [FIXED_LINE], "the same words for all"
    [kept] = [r.getMessage() for r in caplog.records if "kept a new candidate" in r.getMessage()]
    assert "“Propose a ticket” title" in kept and MOVED_FIELD not in kept, "never the value"

    await lab.changes.deploy(CHANGE, CAROL)
    await lab.fix_lab.lab.approvals.work_once()
    deploy = await lab.fix_lab.deploys.of_subject(CHANGE)
    assert deploy is not None and deploy.approval_id is not None
    page = await lab.fix_lab.page(str(deploy.approval_id), user="bob")
    assert page["change"]["fixed"] == [FIXED_LINE]
    ask = await lab.changes.ask(deploy)
    assert FIXED_LINE in getattr(ask, "in_short", ""), "the Teams card names it too"


# Test 4: nothing is written or posted


async def test_a_fix_writes_nothing_and_posts_nothing(lab: Lab):
    await lab.checked()
    n8n, channel = lab.fix_lab.lab.n8n, lab.fix_lab.lab.channel
    sent, posted = len(n8n.sent), len(channel.posted)
    await lab.call_start(ALICE)
    plan = fixed_plan(await lab.candidate())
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


# The 10 Dec review of #420


async def fixed_change(lab: Lab) -> None:
    """Carol's change was fixed by Fix it for me, which Alice asked for, and checked again."""
    await lab.checked()
    await lab.call_start(ALICE)
    plan = fixed_plan(await lab.candidate())
    await lab.proven(plan)
    await lab.store(plan)
    await lab.simulations.settle()


async def test_a_fixed_version_that_fails_when_checked_again_is_never_called_fixed(lab: Lab):
    """The fixed version is tried on practice systems again, as any read-back is. When a case
    fails there, the panel says so and points to the sandbox, and never says it was fixed."""
    lab.driver.answers = [failing(), failing()]
    await fixed_change(lab)
    after = await lab.view()

    assert after["state"] == "checked"
    assert after["simulation"]["passed"] < after["simulation"]["tried"], "a case failed again"
    assert (after["refinement"]["state"], after["refinement"]["said"]) == ("refined", NOT_HELD_SAID)
    assert after["refinement"]["can_start"] is False, "each candidate is fixed once"
    assert (await lab.view(BOB))["refinement"]["said"] == NOT_HELD_SAID, "the same words for all"


async def test_a_change_opened_again_keeps_the_fix_in_the_copy(lab: Lab):
    """I15: Edit in the sandbox puts the fixed version into Carol's copy, not the one Done read
    before the fix. Done with no edit keeps the fix as the candidate, so nothing is lost, and the
    fix isn't offered again for it."""
    await fixed_change(lab)
    fixed = await lab.candidate()

    reopened = await lab.changes.open(lab.use_case_id, CAROL)
    assert getattr(reopened, "state", None) == "open"
    assert lab.sandbox.adopted == ["copy"], "the copy is changed in place, where Carol edits it"
    [held] = [n for n in lab.sandbox.held["copy"]["nodes"] if n["name"] == PROPOSE]
    assert held["parameters"]["title"] == MOVED_FIELD, "the copy holds the fix"

    done = await lab.changes.done(CHANGE, CAROL)
    assert getattr(done, "state", None) in ("read_back", "checked"), done
    await lab.simulations.settle()
    after = await lab.view()

    [block] = [b for b in (await lab.candidate()).blocks if b.name == PROPOSE]
    assert block.parameters["title"] == MOVED_FIELD, "Done read the fix back"
    assert [b.parameters for b in (await lab.candidate()).blocks] == [
        b.parameters for b in fixed.blocks
    ]
    assert after["refinement"]["state"] != "offered", after["refinement"]


async def test_a_start_the_runtime_never_took_can_be_tried_again(lab: Lab):
    """Should fix 2. Nothing was tried, so the one fix of this candidate isn't used up."""
    await lab.checked()
    lab.runtime.raises = True

    refused = await lab.changes_start(ALICE)

    assert getattr(refused, "words", None) == NOT_STARTED
    assert (await lab.view())["refinement"]["state"] == "offered"
    lab.runtime.raises = False
    assert (await lab.call_start(ALICE))["refinement"]["state"] == "refining"


async def test_the_route_says_the_runtime_didn_t_start_it(lab: Lab):
    await lab.checked()
    lab.runtime.raises = True

    r = await lab.fix_lab.call("carol", "POST", f"/api/v1/changes/{CHANGE}/refinements")

    assert (r.status_code, r.json()["detail"]) == (409, NOT_STARTED), "words the panel shows"


async def test_safety_who_asked_for_the_fix_can_t_approve_its_deploy(lab: Lab):
    """Should fix 3, ADR 0055's test 3: the asker is a party, so their yes is refused."""
    await fixed_change(lab)
    pressed = await lab.changes.deploy(CHANGE, CAROL)
    assert getattr(pressed, "state", None) == "sent"
    await lab.fix_lab.lab.approvals.work_once()
    deploy = await lab.fix_lab.deploys.of_subject(CHANGE)
    assert deploy is not None and deploy.approval_id is not None
    approval_id = str(deploy.approval_id)

    alice = await lab.fix_lab.decide(approval_id, "alice")
    bob = await lab.fix_lab.decide(approval_id, "bob")

    assert alice.status_code == 403, "Alice asked for the fix in it"
    assert bob.status_code == 201, bob.text


async def test_a_fix_s_rounds_count_in_what_it_says_once_fixed(lab: Lab):
    """Should fix 3. Through the coordinator's own routes: a round, then the fixed version."""
    await lab.checked()
    await lab.call_start(ALICE)
    [asked] = lab.runtime.started
    fix_id = asked.request.fix_id
    base = f"/internal/v1/changes/{CHANGE}/refinements/{fix_id}"
    headers = {FIX_TOKEN_HEADER: asked.token}
    client = lab.fix_lab.lab.client
    round_one = {
        "kind": "fix_round",
        "data": {"fix_id": fix_id, "round": 1, "passed": 1, "scenarios": 1, "progress": True},
    }
    plan = fixed_plan(await lab.candidate())
    await lab.proven(plan)

    noted = await client.post(f"{base}/events", json=round_one, headers=headers)
    body = {"version": plan.model_dump(mode="json"), "cause": CAUSE}
    stored = await client.post(f"{base}/revisions", json=body, headers=headers)
    assert noted.status_code == 200, noted.text
    assert stored.status_code == 200, stored.text
    proposed = {"kind": "fix_proposed", "data": {"fix_id": fix_id, **stored.json()}}
    told = await client.post(f"{base}/events", json=proposed, headers=headers)
    await lab.simulations.settle()

    assert told.json() == {"refused": None}, told.text
    after = await lab.view()
    assert (after["refinement"]["state"], after["refinement"]["said"]) == ("refined", fixed_said(1))


async def test_refusals_on_this_route_name_fix_it_for_me(lab: Lab):
    """Should fix 4. One name per fact: the button says Fix it for me, and so do its refusals."""
    await lab.checked()
    await lab.call_start(ALICE)
    assert getattr(await lab.changes_start(ALICE), "words", None) == FIXING_NOW

    lab.refinements.settings = RefineSettings(on=False, signing_key=KEY, platform_url="x")
    assert getattr(await lab.changes_start(ALICE), "words", None) == FIX_OFF


async def test_a_model_gone_since_the_offer_is_named_in_fix_it_for_me_s_words(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    await lab.checked()
    shown = iter([True, False])
    access = lab.models.access

    async def once() -> Any:
        return await access() if next(shown) else None

    monkeypatch.setattr(lab.models, "access", once)

    assert getattr(await lab.changes_start(ALICE), "words", None) == NO_MODEL_FIX


async def test_nothing_is_offered_for_a_copy_no_plan_holds(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    """Nit: no button that would answer "This change can't be fixed here.", as a copy with
    something a plan can't hold would."""
    assert (await lab.checked())["refinement"] is not None

    async def no_plan(_: str) -> None:
        return None

    monkeypatch.setattr(lab.fix_lab.lab.drafted, "change_plan", no_plan)

    assert (await lab.view())["refinement"] is None


async def test_the_fixed_candidate_and_its_mark_are_kept_together(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    """Nit: one transaction. Should keeping the mark fail, the candidate stays as it was, so a
    fixed copy is never labelled "I couldn't fix it"."""
    await lab.checked()
    async with lab.fix_lab.db.connection("builder") as conn:
        before = await (
            await conn.execute("SELECT digest FROM builder.changes WHERE change_id = %s", (CHANGE,))
        ).fetchone()
    assert before is not None
    await lab.call_start(ALICE)
    plan = fixed_plan(await lab.candidate())
    await lab.proven(plan)

    async def breaks(*_: object) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr("platform_api.builder.change_refinements._mark_refined", breaks)
    with pytest.raises(RuntimeError):
        await lab.store(plan)

    assert await kept(lab) == (before["digest"], 0)


async def kept(lab: Lab) -> tuple[str, int]:
    """The change's candidate, and how many fixes of it were kept."""
    async with lab.fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT c.digest, (SELECT count(*) FROM builder.change_refinements r"
                " WHERE r.change_id = c.change_id AND r.refined_digest IS NOT NULL) AS kept"
                " FROM builder.changes c WHERE c.change_id = %s",
                (CHANGE,),
            )
        ).fetchone()
    assert row is not None
    return row["digest"], row["kept"]


# The 12 Dec safety review of #420


async def test_a_fix_whose_time_ran_out_while_it_was_laid_out_is_never_kept(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
):
    """`store` reads the refinement before it lays out the plan. A fix whose 20 minutes run out
    meanwhile is refused where the candidate is written, under the refinement's own lock."""
    await lab.checked()
    await lab.call_start(ALICE)
    plan = fixed_plan(await lab.candidate())
    await lab.proven(plan)
    drafted = lab.fix_lab.lab.drafted
    laid = drafted.fix_laid

    async def slow(*args: Any, **kwargs: Any) -> Any:
        lab.fix_lab.clock.later(minutes=21)
        return await laid(*args, **kwargs)

    monkeypatch.setattr(drafted, "fix_laid", slow)
    before = await kept(lab)

    with pytest.raises(NotStored) as refused:
        await lab.store(plan)

    assert refused.value.words == ENDED
    assert await kept(lab) == before == (before[0], 0), "the candidate stays as it was"
    assert (await lab.view())["refinement"]["state"] != "refined"


async def test_a_fix_that_ran_out_of_time_with_nothing_kept_is_offered_again(lab: Lab):
    """A fix that died midway, as when the AI service restarted, kept nothing. Once its time is
    up, Fix it for me is offered again and a press starts it, never "fixed once already"."""
    await lab.checked()
    await lab.call_start(ALICE)
    lab.fix_lab.clock.later(minutes=21)

    shown = (await lab.view())["refinement"]

    assert (shown["state"], shown["can_start"]) == ("offered", True)
    assert (await lab.call_start(ALICE))["refinement"]["state"] == "refining"
    assert len(lab.runtime.started) == 2


async def test_a_fix_that_gave_up_says_so_when_pressed_again(lab: Lab):
    """A fix that handed back kept nothing, so a press never says it was fixed."""
    await lab.checked()
    await lab.call_start(ALICE)
    fix_id = await lab.fix_id()
    back = FixHandedBackData(fix_id=fix_id, why="no_progress")
    assert await lab.refinements.note(CHANGE, fix_id, back) is None

    refused = await lab.changes_start(ALICE)

    assert getattr(refused, "words", None) == TRIED_ONCE
    assert (await lab.view())["refinement"]["state"] == "gave_up"


async def test_a_fix_that_gave_up_on_a_result_since_tried_again_is_offered_again(lab: Lab):
    """Browser check of 025bc0203: a fix that gave up on a practice result an older grade graded
    still held the change once that result was tried again, so the panel kept "I couldn’t fix
    it" and Fix it for me never came back. A fix that ended with nothing kept holds the candidate
    only while the result it worked from is the one shown."""
    await lab.checked()
    await lab.call_start(ALICE)
    fix_id = await lab.fix_id()
    back = FixHandedBackData(fix_id=fix_id, why="widened", widened_by="cant_check")
    assert await lab.refinements.note(CHANGE, fix_id, back) is None
    assert (await lab.view())["refinement"]["state"] == "gave_up"

    lab.fix_lab.clock.later(minutes=1)
    async with lab.fix_lab.db.connection("builder") as conn:
        found = await (
            await conn.execute("SELECT digest FROM builder.changes WHERE change_id = %s", (CHANGE,))
        ).fetchone()
    assert found is not None
    await graded_before(lab.fix_lab.db, found["digest"])
    lab.driver.answers = [failing()]
    assert (await lab.view())["simulation"]["state"] == "running", "tried again as it is read"
    await lab.simulations.settle()

    shown = (await lab.view())["refinement"]
    assert shown == {
        "state": "offered",
        "said": OFFERED,
        "rounds": [],
        "revision": None,
        "ends_by": None,
        "can_start": True,
    }
    assert (await lab.call_start(ALICE))["refinement"]["state"] == "refining"
    assert len(lab.runtime.started) == 2


async def test_an_outdated_result_releases_a_fix_that_kept_nothing_at_most_twice(lab: Lab):
    """Safety review of 111d7a669: adding or removing a write tool on an agent card the candidate
    names grades its practice result again, and each time released the fix that kept nothing, so
    one candidate could be fixed without limit. Two fixes on a candidate may be released, so it
    costs at most three paid fixes. The third holds it, shown with no button."""
    await lab.checked()
    async with lab.fix_lab.db.connection("builder") as conn:
        found = await (
            await conn.execute("SELECT digest FROM builder.changes WHERE change_id = %s", (CHANGE,))
        ).fetchone()
    assert found is not None
    for tried in (1, 2, 3):
        assert (await lab.call_start(ALICE))["refinement"]["state"] == "refining"
        back = FixHandedBackData(fix_id=await lab.fix_id(), why="no_progress")
        assert await lab.refinements.note(CHANGE, await lab.fix_id(), back) is None
        lab.fix_lab.clock.later(minutes=1)
        await graded_before(lab.fix_lab.db, found["digest"])
        lab.driver.answers = [failing()]
        assert (await lab.view())["simulation"]["state"] == "running", f"try {tried}"
        await lab.simulations.settle()
        shown = (await lab.view())["refinement"]
        if tried < 3:
            assert (shown["state"], shown["can_start"]) == ("offered", True), f"try {tried}"

    assert (shown["state"], shown["can_start"]) == ("gave_up", False)
    refused = await lab.changes_start(ALICE)
    assert getattr(refused, "words", None) == TRIED_ONCE
    assert len(lab.runtime.started) == 3


async def test_a_fix_that_never_tried_a_change_never_says_a_change_failed(lab: Lab):
    """Walk of 12 Dec 2026: the cases failed by running to the end, named no block, and the fix
    gave up with no change tried. The panel said "Nothing it tried passed every case." It now
    says why no change was tried."""
    await lab.checked()
    await lab.call_start(ALICE)
    fix_id = await lab.fix_id()
    turned = {"kind": "happy_path", "verdict": "failed", "step": None, "why": "finished"}
    await lab.refinements.simulated_on(fix_id, await lab.candidate(), {"happy_path": turned})
    back = FixHandedBackData(fix_id=fix_id, why="gave_up")
    assert await lab.refinements.note(CHANGE, fix_id, back) is None

    said = (await lab.view())["refinement"]["said"]

    assert said == f"I couldn’t fix it. {NO_BLOCK_NAMED}"
    assert OTHERWISE not in said


async def test_a_fix_whose_change_failed_says_nothing_it_tried_passed(lab: Lab):
    await lab.checked()
    await lab.call_start(ALICE)
    fix_id = await lab.fix_id()
    for data in (
        FixHandoffData(
            fix_id=fix_id, handoff=1, to="fix_drafter", blocks=[PROPOSE], found="inside"
        ),
        FixRoundData(fix_id=fix_id, round=1, passed=1, scenarios=2, progress=True),
        FixHandedBackData(fix_id=fix_id, why="gave_up"),
    ):
        assert await lab.refinements.note(CHANGE, fix_id, data) is None

    assert (await lab.view())["refinement"]["said"] == f"I couldn’t fix it. {OTHERWISE}"


async def test_deploy_to_live_waits_while_a_fix_is_under_way(lab: Lab):
    """The page and the press say the same: not while Fix it for me works on it (walk, 12 Dec)."""
    await lab.checked()
    await lab.call_start(ALICE)

    view = await lab.view()
    pressed = await lab.changes.deploy(CHANGE, CAROL)

    assert (view["can_deploy"], view["why_not_deploy"]) == (False, FIXING_SAID)
    assert getattr(pressed, "words", None) == FIXING_SAID
