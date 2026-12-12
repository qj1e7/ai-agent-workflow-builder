"""Fix it for me on a change whose test run failed (ADR 0055, amended 6 Dec 2026). A change's
Deploy to live tried its version beside the version in use, and that test run stopped. A fix
starts from the change's version, keeps the change's edits and changes only the failed part. It
goes live as any fix does, beside the version in use it was made from, with the change's people
among its parties. A new workflow's draft, a fix of a fix and a version that isn't live stay
refused, each in its own words."""

from collections.abc import Awaitable, Callable
from typing import Any, cast

import pytest

from platform_api.builder import fixes as fixes_module
from platform_api.builder.changes import STALE as CHANGE_STALE
from platform_api.builder.changes import TEST_FAILED as CHANGE_TEST_FAILED
from platform_api.builder.changes import Changes, ChangeView, Rules, candidate_of
from platform_api.builder.deploys import TEST_FAILED as DEPLOY_TEST_FAILED
from platform_api.builder.deploys import Passed, Stop
from platform_api.builder.fixes import (
    DRAFT_NOT_LIVE,
    DRAFT_RAN_LIVE_NOW,
    NEWER,
    NOT_DEPLOYED,
    NOT_HELD,
    NOT_IN_THE_WORKFLOW,
    NOT_LIVE_YET,
    OUTSIDE,
    STALE,
    STILL_ENDING,
)
from platform_api.builder.place_links import Named
from platform_api.builder.simulations import Simulations
from platform_api.builder.versions import Made
from platform_api.db import json
from platform_api.monitoring import FixStartedData, RunFailedData
from platform_api.orchestration import WorkflowPlan, sandbox_form, workflow_digest
from platform_api.shared import (
    OLD_VERSION_NOT_DEPLOYED,
    TEAM_TIME_ZONE,
    VERSION_NOT_DEPLOYED,
    RunId,
)
from tests.support import ALICE, CAROL
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import drafted
from tests.test_fix_after_a_change import document_of, went_live
from tests.test_fix_approval import (
    ASK,
    LATER_RUN,
    PROPOSE,
    READ,
    RUN,
    TRIED_DRAFT,
    FixLab,
    asking,
    fix_lab,
    fixed,
    workflow_digest_of,
)

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab"]

CHANGE = "chg_01CAROL"
CHANGE_DEPLOY = "dep_01CHANGE"
CHANGE_DRAFT = "v-change"
"""The n8n draft the change's deploy wrote beside the version in use, which its test run ran."""
CAROLS_SUBJECT = "={{ 'Release ' + $json.tag }}"
OTHER_CHANGE = "chg_01BOB"

type Edit = Callable[[dict[str, Any]], None]


def carols_subject(copy: dict[str, Any]) -> None:
    """Carol's change sets the ticket's subject, on the block where its test run then stops."""
    [propose] = [n for n in copy["nodes"] if n["name"] == PROPOSE]
    propose["parameters"]["subject"] = CAROLS_SUBJECT


def one_approver(copy: dict[str, Any]) -> None:
    """Carol's change lowers the Ask an Approver step from two Approvers to one."""
    [ask] = [n for n in copy["nodes"] if n["name"] == ASK]
    ask["parameters"]["approvers"] = 1


async def change_failed_its_test_run(
    fix_lab: FixLab,
    use_case_id: str,
    edit: Edit = carols_subject,
    *,
    state: str = "test_failed",
    opened_by: str = "carol",
    pressed_by: str = "carol",
) -> dict[str, Any]:
    """Carol changed version 1 through a sandbox copy and pressed its Deploy to live with
    approval off, and the deploy wrote it over n8n's draft and ran it as its test run, RUN, which
    stopped: the deploy ended as `state`."""
    base = await document_of(fix_lab, use_case_id, 1)
    copy = sandbox_form(base)
    edit(copy)
    document = candidate_of(copy, base, {}, use_case_id)
    digest = workflow_digest(document)
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
            " base_digest, opened_by, opened_at, copy_id, document, digest, grade, findings,"
            " read_back_at, test_failed_at) VALUES (%s, %s, 'Release check', 1, %s, %s, %s,"
            " 'copy', %s, %s, 'can_run', '[]', %s, %s)",
            (
                CHANGE,
                use_case_id,
                workflow_digest(base),
                opened_by,
                uow.now,
                json(document),
                digest,
                uow.now,
                uow.now if state == "test_failed" else None,
            ),
        )
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, subject_id, revision, digest,"
            " state, pressed_by, pressed_at, approval, approval_off_by, approval_off_at, version,"
            " n8n_version_id, test_run_id) VALUES (%s, %s, %s, 2, %s, %s, %s, %s, 'off', 'bob',"
            " %s, 1, %s, %s)",
            (
                CHANGE_DEPLOY,
                use_case_id,
                CHANGE,
                digest,
                state,
                pressed_by,
                uow.now,
                uow.now,
                CHANGE_DRAFT,
                RUN,
            ),
        )
        await uow.conn.execute(
            "INSERT INTO builder.tried_versions (n8n_version_id, use_case_id, document, digest,"
            " tried_by, tried_at) VALUES (%s, %s, %s, %s, %s, %s)",
            (CHANGE_DRAFT, use_case_id, json(document), digest, pressed_by, uow.now),
        )
    return document


async def stopped_in_the_change(fix_lab: FixLab, edit: Edit = carols_subject) -> str:
    """Version 1 is live, Carol's change of it failed its test run at Propose a ticket."""
    use_case_id = await fix_lab.set_up()
    await change_failed_its_test_run(fix_lab, use_case_id, edit)
    await fix_lab.stop(use_case_id, ran=CHANGE_DRAFT)
    return use_case_id


def subject_of(plan: WorkflowPlan) -> object:
    return next(b for b in plan.blocks if b.name == PROPOSE).parameters["subject"]


# Test 1: offered, from the change's version


async def test_a_change_s_failed_test_run_is_offered_a_fix_that_starts_from_the_change(
    fix_lab: FixLab,
):
    """Test 1. The run is the change's deploy's own test run and ran the change's version, so
    the fix starts from the change's copy as Done read it back, and its start names the change."""
    use_case_id = await stopped_in_the_change(fix_lab)

    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (True, None)
    asked = await fix_lab.ask()

    change = await fix_lab.lab.drafted.change_plan(CHANGE)
    in_use = await fix_lab.lab.drafted.version_plan(use_case_id, 1)
    assert change is not None and in_use is not None
    assert fix_lab.stopped() == change.plan, "the change's read-back plan"
    assert subject_of(fix_lab.stopped()) == CAROLS_SUBJECT != subject_of(in_use.plan)
    [started] = [e.data for e in await fix_lab.fix_events() if e.kind == "fix_started"]
    assert isinstance(started, FixStartedData)
    assert (started.fix_id, started.change_id) == (asked["fix_id"], CHANGE)


async def test_the_fix_of_a_change_keeps_the_change_s_edits_and_is_the_next_version(
    fix_lab: FixLab,
):
    await stopped_in_the_change(fix_lab)
    await fix_lab.ask()
    await fix_lab.proven()

    stored = await fix_lab.store()

    assert stored.status_code == 200, stored.text
    assert stored.json()["version"] == 2, "the next version of the version in use"


# Test 2: the scope is the change's version


async def test_a_store_that_changes_another_block_of_the_change_is_refused(fix_lab: FixLab):
    """Test 2. The scope check measures against the change's version, not the version in use."""
    await stopped_in_the_change(fix_lab)
    await fix_lab.ask()
    stopped = fix_lab.stopped()
    wider = fixed(stopped).model_copy(
        update={
            "blocks": [
                b.model_copy(update={"parameters": {**b.parameters, "note": "also"}})
                if b.name == READ
                else b
                for b in fixed(stopped).blocks
            ]
        }
    )
    await fix_lab.proven(wider)

    refused = await fix_lab.store(wider)

    assert (refused.status_code, refused.json()["detail"]) == (422, OUTSIDE)


async def test_a_store_that_puts_the_change_s_other_block_back_as_in_use_is_refused(
    fix_lab: FixLab,
):
    """Test 2, red team. Carol's change lowered the Ask an Approver step, then its test run
    stopped at Propose a ticket. A "fix" that also puts the step back as the version in use had
    it reaches past the failed part, though it matches the version in use there."""
    fix_lab.lab.drafter.answers = [drafted(asking(release_check()))]
    await stopped_in_the_change(fix_lab, one_approver)
    await fix_lab.ask()
    stopped = fix_lab.stopped()
    assert next(b for b in stopped.blocks if b.name == ASK).parameters["approvers"] == 1
    put_back = asking(fixed(stopped), 2)
    await fix_lab.proven(put_back)

    refused = await fix_lab.store(put_back)

    assert (refused.status_code, refused.json()["detail"]) == (422, OUTSIDE)


# Test 3: it goes live as any fix does


def changes_of(fix_lab: FixLab) -> Changes:
    """The builder's changes, as they read where a change stands."""
    return Changes(
        fix_lab.db,
        fix_lab.lab.approvals,
        None,
        None,
        Simulations(fix_lab.db, None),
        cast(Rules, None),
        fix_lab.deploys,
        TEAM_TIME_ZONE.key,
    )


async def change_reads(fix_lab: FixLab, change_id: str = CHANGE) -> tuple[str, str]:
    view = await changes_of(fix_lab).view(change_id, CAROL)
    assert isinstance(view, ChangeView)
    return view.state, view.said


async def test_its_deploy_tries_it_beside_the_version_the_change_was_made_from_then_it_is_on(
    fix_lab: FixLab,
):
    """Test 3. Deploy to live moves the fixed version beside the version in use, from the
    change's base version, as the one real test run. Once it passed, the next version holds
    the fixed document, which a later fix reads with the change's edits, and the change still
    reads as its test run left it."""
    use_case_id = await stopped_in_the_change(fix_lab)
    pressed = await fix_lab.pressed()
    fix_id = pressed["fix_id"]
    assert (await fix_lab.decide(pressed["approval_id"], "bob")).status_code == 201
    await fix_lab.work()
    page = await fix_lab.page(pressed["approval_id"])

    assert (fix_lab.tries.done, fix_lab.tries.beside) == (["test run"], [1])
    assert await change_reads(fix_lab) == (
        "test_failed",
        f"{CHANGE_TEST_FAILED} Version 1 keeps running.",
    )
    assert [workflow_digest_of(d) for d in fix_lab.tries.tried] == [page["digest"]]
    assert subject_of(fixed(fix_lab.stopped())) == CAROLS_SUBJECT
    deploy = await fix_lab.deploys.of_subject(fix_id)
    assert deploy is not None and deploy.test_run_id == "run_01TEST", "bound to its own test run"

    fix_lab.trials.answer = Passed()
    await fix_lab.work()
    assert fix_lab.tries.done == ["test run", "turned on"]
    assert (await fix_lab.view(fix_id))["state"] == "on"
    async with fix_lab.db.connection("builder") as conn:
        kept = await (
            await conn.execute(
                "SELECT plan, document FROM builder.fixes WHERE fix_id = %s", (fix_id,)
            )
        ).fetchone()
    assert kept is not None
    # The builder's put live keeps the tried document as the next version.
    await went_live(fix_lab, use_case_id, kept["document"], Made("fixed", ALICE.user_id, "page"), 2)
    second = await fix_lab.lab.drafted.version_plan(use_case_id, 2)
    assert second is not None and second.plan == WorkflowPlan.model_validate(kept["plan"])
    assert subject_of(second.plan) == CAROLS_SUBJECT, "the change's edit, kept"
    assert await change_reads(fix_lab) == ("test_failed", CHANGE_TEST_FAILED), "no longer says v1"


async def test_a_fix_of_a_change_whose_test_run_failed_puts_the_version_in_use_back(
    fix_lab: FixLab,
):
    """D5's put back holds for a fix of a change: its version doesn't stay in n8n's draft."""
    use_case_id = await stopped_in_the_change(fix_lab)
    pressed = await fix_lab.pressed()
    assert (await fix_lab.decide(pressed["approval_id"], "bob")).status_code == 201
    await fix_lab.work()
    deploy = await fix_lab.deploys.of_subject(pressed["fix_id"])
    assert deploy is not None

    fix_lab.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await fix_lab.work()

    assert (await fix_lab.view(pressed["fix_id"]))["state"] == "test_failed"
    assert fix_lab.tries.put_back == [(use_case_id, TRIED_DRAFT, deploy.deploy_id)]


# Test 5: the approval page


async def test_the_page_leads_with_the_change_and_marks_the_fix_s_part(fix_lab: FixLab):
    """Test 5. Carol's change lowered the Ask an Approver step, then the fix moved a field
    elsewhere. The page says it fixes a change, leads with the change's edits from the version
    in use, and marks the fix's part. Its Approver line is measured against the version in use,
    so it fails, and its scope line is about the fix against the change."""
    fix_lab.lab.drafter.answers = [drafted(asking(release_check()))]
    await stopped_in_the_change(fix_lab, one_approver)
    pressed = await fix_lab.pressed()

    page = await fix_lab.page(pressed["approval_id"])

    evidence = page["fix"]
    of_change = evidence["of_a_change"]
    assert (of_change["change_id"], of_change["words"], of_change["made_by"]) == (
        CHANGE,
        "Fixes a change that didn’t pass its test run.",
        "Carol",
    )
    assert len(of_change["changes"]) == 1 and ASK in of_change["changes"][0]
    assert len(evidence["changes"]) == 1 and PROPOSE in evidence["changes"][0], "the fix's part"
    assert evidence["approvers"] == [], "the fix changes no step's count"
    words = {c["check"]: (c["passed"], c["words"]) for c in evidence["checks"]}
    assert words["approvers_kept"] == (
        False,
        "An Ask an Approver step was removed or asks fewer Approvers.",
    )
    assert words["inside_the_failed_part"] == (
        True,
        "The fix stays inside the blocks where the change’s test run stopped.",
    )
    assert words["settings_unchanged"] == (True, "No setting a person filled changed.")
    state = await fix_lab.lab.approvals.latest(pressed["fix_id"])
    assert state is not None
    assert state.request.in_short == (
        f"A fix for a change that didn’t pass its test run. {of_change['changes'][0]}"
    )


def reads_another_repository(copy: dict[str, Any]) -> None:
    """Carol's change also reads another repository."""
    carols_subject(copy)
    [read] = [n for n in copy["nodes"] if n["name"] == READ]
    read["parameters"]["place"] = "acme/new-repo"


async def test_the_read_list_counts_the_change_s_reads_against_the_version_in_use(
    fix_lab: FixLab,
):
    """The Fable review of D4, m3. The fix doesn't add the repository, but the version it puts
    live does, so the read list names it. The page shows it with what differs from the version
    in use, not as the fix's part."""
    fix_lab.lab.drafter.answers = [drafted(asking(release_check()))]
    await stopped_in_the_change(fix_lab, reads_another_repository)
    fix_lab.places.places[("repository", "acme/new-repo")] = Named("acme/new-repo", "acme/new-repo")
    pressed = await fix_lab.pressed()

    evidence = (await fix_lab.page(pressed["approval_id"]))["fix"]

    assert evidence["read_list"] == (
        "Once it is deployed to live, “acme/new-repo” joins the team’s list of repositories any "
        "workflow may read."
    )
    assert not any("acme/new-repo" in line for line in evidence["changes"]), "not the fix's part"
    assert any(READ in line for line in evidence["of_a_change"]["changes"])


async def test_an_in_use_plan_that_can_t_be_read_shows_no_read_list_and_fails_its_lines(
    fix_lab: FixLab, monkeypatch: pytest.MonkeyPatch
):
    """The Fable review of D4, m3. The read list of a fix of a change is measured against the
    version in use. When that plan can't be read, the page never measures it against the
    change's own version instead, which would hide the change's reads: it shows no read list,
    and the Approver line fails."""
    fix_lab.lab.drafter.answers = [drafted(asking(release_check()))]
    await stopped_in_the_change(fix_lab)
    pressed = await fix_lab.pressed()
    measured: list[WorkflowPlan] = []
    read_list = fixes_module._read_list

    def spied(stopped: WorkflowPlan, fixed: WorkflowPlan) -> str | None:
        measured.append(stopped)
        return read_list(stopped, fixed)

    async def unreadable(row: object, ran: object) -> None:
        return None

    monkeypatch.setattr(fixes_module, "_read_list", spied)
    monkeypatch.setattr(fix_lab.fixes, "_in_use", unreadable)

    evidence = (await fix_lab.page(pressed["approval_id"]))["fix"]

    assert measured == [], "never measured against the change's own version"
    assert evidence["read_list"] is None
    passed = {c["check"]: c["passed"] for c in evidence["checks"]}
    assert (passed["approvers_kept"], passed["settings_unchanged"]) == (False, False)


async def test_a_fix_of_a_live_version_keeps_its_page_as_it_was(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    pressed = await fix_lab.pressed()
    page = await fix_lab.page(pressed["approval_id"])
    assert page["fix"]["of_a_change"] is None
    words = {c["check"]: c["words"] for c in page["fix"]["checks"]}
    assert words["inside_the_failed_part"] == (
        "The change stays inside the blocks where the run stopped."
    )
    state = await fix_lab.lab.approvals.latest(pressed["fix_id"])
    assert state is not None and state.request.in_short == "A fix for a run that stopped."


# Test 6: a newer version


async def test_a_newer_version_drops_a_fix_of_a_change_that_still_waits(fix_lab: FixLab):
    """Test 6, as for any fix (section 7)."""
    use_case_id = await stopped_in_the_change(fix_lab)
    pressed = await fix_lab.pressed()
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET current_version = 2 WHERE use_case_id = %s",
            (use_case_id,),
        )
    page = await fix_lab.page(pressed["approval_id"])
    assert (page["you_can_decide"], page["why_not"]) == (False, STALE)
    after = await fix_lab.view(pressed["fix_id"])
    assert (after["state"], after["said"]) == ("dropped", STALE)


async def moved_in_use(fix_lab: FixLab, use_case_id: str) -> None:
    """A new version of the workflow went live, made from version 1."""
    document = await document_of(fix_lab, use_case_id, 1)
    await went_live(fix_lab, use_case_id, document, Made("changed", ALICE.user_id, "page"), 2)


async def rewritten_in_place(fix_lab: FixLab, use_case_id: str) -> None:
    """Version 1's document was rewritten where it is kept, as n8n taking a deleted workflow
    back does, so it is no longer the document the change was made from."""
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET document = document || '{\"pinData\": {}}'"
            " WHERE use_case_id = %s AND version = 1",
            (use_case_id,),
        )


async def change_digest_moved(fix_lab: FixLab, use_case_id: str) -> None:
    """The change now names another version than its deploy tried."""
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.changes SET digest = 'another' WHERE change_id = %s", (CHANGE,)
        )


MEANWHILE: list[Any] = [
    pytest.param(moved_in_use, NEWER, id="a newer version"),
    pytest.param(rewritten_in_place, NOT_HELD, id="the version in use rewritten"),
    pytest.param(change_digest_moved, NOT_HELD, id="the change's digest moved"),
]


@pytest.mark.parametrize(("meanwhile", "words"), MEANWHILE)
async def test_the_start_checks_the_version_in_use_and_the_change_again_after_the_offer(
    fix_lab: FixLab, meanwhile: Callable[[FixLab, str], Awaitable[None]], words: str
):
    """Test 6. The version in use moved between the offer and the start, or the change no
    longer holds the version its test run ran, checked by the change's digest."""
    use_case_id = await stopped_in_the_change(fix_lab)
    offer = await fix_lab.fixes.offer(RUN)
    assert offer.can is True

    await meanwhile(fix_lab, use_case_id)

    refused = await fix_lab.ask(status=409)
    assert refused["detail"] == words
    assert fix_lab.runtime.started == []
    assert await fix_lab.fix_events() == []


@pytest.mark.parametrize(("meanwhile", "words"), MEANWHILE)
async def test_the_store_of_the_start_checks_them_under_the_workflow_s_lock(
    fix_lab: FixLab,
    meanwhile: Callable[[FixLab, str], Awaitable[None]],
    words: str,
    monkeypatch: pytest.MonkeyPatch,
):
    """Test 6. The same, when it happens after the start read the run and before it keeps the
    fix: the check that keeps it holds the workflow's lock, so nothing slips in between."""
    use_case_id = await stopped_in_the_change(fix_lab)
    drafted = fix_lab.lab.drafted
    facts = drafted.drafter_facts

    async def meanwhile_then_facts() -> Any:
        await meanwhile(fix_lab, use_case_id)
        return await facts()

    monkeypatch.setattr(drafted, "drafter_facts", meanwhile_then_facts)

    refused = await fix_lab.ask(status=409)

    assert refused["detail"] == words
    assert fix_lab.runtime.started == []
    assert await fix_lab.fix_events() == []


async def test_a_fix_of_a_change_that_goes_live_makes_an_open_change_stale(fix_lab: FixLab):
    """Test 6. Bob opened another change of version 1 meanwhile. Whichever goes live first makes
    the other stale: here the fix."""
    use_case_id = await stopped_in_the_change(fix_lab)
    pressed = await fix_lab.pressed()
    await opened_meanwhile(fix_lab, use_case_id)
    assert (await change_reads(fix_lab, OTHER_CHANGE))[0] == "open"
    assert (await fix_lab.decide(pressed["approval_id"], "bob")).status_code == 201
    await fix_lab.work()
    fix_lab.trials.answer = Passed()
    await fix_lab.work()
    assert (await fix_lab.view(pressed["fix_id"]))["state"] == "on"
    await moved_in_use(fix_lab, use_case_id)

    assert await change_reads(fix_lab, OTHER_CHANGE) == ("abandoned", CHANGE_STALE)
    assert (await change_reads(fix_lab))[0] == "test_failed", "the fixed change stays as it ended"


async def opened_meanwhile(fix_lab: FixLab, use_case_id: str) -> None:
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
            " base_digest, opened_by, opened_at, copy_id) VALUES (%s, %s, 'Release check', 1,"
            " 'base', 'bob', %s, 'copy-2')",
            (OTHER_CHANGE, use_case_id, uow.now),
        )


# Test 7: what stays refused


async def never_went_live(fix_lab: FixLab, use_case_id: str) -> None:
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_cases SET draft = true WHERE use_case_id = %s", (use_case_id,)
        )


async def a_draft_test_run(fix_lab: FixLab, use_case_id: str) -> None:
    """D5: an Operator test-ran the new workflow's draft again after its deploy's test failed."""
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.deploys (deploy_id, use_case_id, state, pressed_by, pressed_at,"
            " approval, approval_off_by, approval_off_at) VALUES ('dep_01DRAFT', %s,"
            " 'test_failed', 'carol', %s, 'off', 'bob', %s)",
            (use_case_id, uow.now, uow.now),
        )
        await uow.conn.execute(
            "INSERT INTO builder.draft_tests (test_id, use_case_id, deploy_id, n8n_workflow_id,"
            " n8n_version_id, run_digest, settings, pressed_by, pressed_at, run_id) VALUES"
            " ('dt_1', %s, 'dep_01DRAFT', 'wf1', 'v-draft', 'run-digest', '{}', 'carol', %s, %s)",
            (use_case_id, uow.now, RUN),
        )


async def a_draft_test_run_of_a_draft(fix_lab: FixLab, use_case_id: str) -> None:
    await a_draft_test_run(fix_lab, use_case_id)
    await never_went_live(fix_lab, use_case_id)


@pytest.mark.parametrize("draft", [never_went_live, a_draft_test_run_of_a_draft])
async def test_a_run_of_a_new_workflow_s_draft_is_refused_in_its_own_words(
    fix_lab: FixLab, draft: Callable[[FixLab, str], Awaitable[None]]
):
    """Test 7. A draft has no version in use for a fix to go live beside, and its own Edit
    changes it."""
    use_case_id = await fix_lab.set_up()
    await draft(fix_lab, use_case_id)
    await fix_lab.stop(use_case_id)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not, offer.instead) == (False, DRAFT_NOT_LIVE, None)
    assert DRAFT_NOT_LIVE == (
        "This draft isn’t live yet, so a fix can’t help. Edit it, then deploy it."
    )
    assert (await fix_lab.ask(status=409))["detail"] == DRAFT_NOT_LIVE


async def test_a_draft_s_test_run_after_the_workflow_went_live_is_refused_in_words_still_true(
    fix_lab: FixLab,
):
    """The Fable review of D4, m2. A draft's test run stays refused once the workflow went
    live, but "This draft isn’t live yet" is no longer true then, and its Edit is gone. The run
    page says what is true now and offers the sandbox copy."""
    use_case_id = await fix_lab.set_up()
    await a_draft_test_run(fix_lab, use_case_id)
    await fix_lab.stop(use_case_id)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not, offer.instead) == (False, DRAFT_RAN_LIVE_NOW, "change")
    assert DRAFT_RAN_LIVE_NOW == (
        "This test ran a draft. The workflow is live now, so change it through a sandbox copy."
    )
    assert (await fix_lab.ask(status=409))["detail"] == DRAFT_RAN_LIVE_NOW


async def test_a_fix_of_a_fix_stays_refused(fix_lab: FixLab):
    """Test 7. A fix's own test run failed: its version never went live, so no fix starts from
    it, whatever change it came from."""
    use_case_id = await stopped_in_the_change(fix_lab)
    pressed = await fix_lab.pressed()
    assert (await fix_lab.decide(pressed["approval_id"], "bob")).status_code == 201
    await fix_lab.work()
    fix_lab.trials.answer = Stop(DEPLOY_TEST_FAILED)
    await fix_lab.work()
    its_test = RunId("run_01TEST")
    await fix_lab.stop(use_case_id, run=its_test, ran=TRIED_DRAFT)

    offer = await fix_lab.fixes.offer(its_test)

    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_LIVE_YET, "change")
    asked = await fix_lab.call("alice", "POST", f"/api/v1/runs/{its_test}/fixes", {})
    assert (asked.status_code, asked.json()["detail"]) == (409, NOT_LIVE_YET)
    assert len(fix_lab.runtime.started) == 1, "only the fix of the change started"


async def test_a_plain_test_run_of_the_draft_a_failed_change_left_stays_refused(fix_lab: FixLab):
    """Test 7, W13d: only the change's deploy's own test run is offered a fix."""
    use_case_id = await stopped_in_the_change(fix_lab)
    await fix_lab.stop(use_case_id, run=LATER_RUN, ran=CHANGE_DRAFT)

    offer = await fix_lab.fixes.offer(LATER_RUN)

    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_LIVE_YET, "change")


async def ended(fix_lab: FixLab, why: str) -> None:
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.changes SET ended_at = %s, ended_why = %s WHERE change_id = %s",
            (uow.now, why, CHANGE),
        )


async def deploy_ended(fix_lab: FixLab, state: str, words: str | None = None) -> None:
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET state = %s, words = %s WHERE deploy_id = %s",
            (state, words, CHANGE_DEPLOY),
        )
        await uow.conn.execute(
            "UPDATE builder.changes SET test_failed_at = NULL, problem = %s WHERE change_id = %s",
            (words, CHANGE),
        )


async def declined(fix_lab: FixLab, use_case_id: str) -> None:
    await ended(fix_lab, "declined")


async def dropped(fix_lab: FixLab, use_case_id: str) -> None:
    await ended(fix_lab, "stale")


async def discarded(fix_lab: FixLab, use_case_id: str) -> None:
    await ended(fix_lab, "abandoned")


async def not_put_live(fix_lab: FixLab, use_case_id: str) -> None:
    """Its test run never started: the move into n8n failed."""
    await deploy_ended(fix_lab, "failed", "n8n didn’t take the new version.")


async def went_live_since(fix_lab: FixLab, use_case_id: str) -> None:
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.changes SET live_at = %s, live_version = 2, test_run_id = %s"
            " WHERE change_id = %s",
            (uow.now, RUN, CHANGE),
        )
    await moved_in_use(fix_lab, use_case_id)


@pytest.mark.parametrize(
    ("end", "words"),
    [
        (declined, NOT_LIVE_YET),
        (dropped, NOT_LIVE_YET),
        (discarded, NOT_LIVE_YET),
        (not_put_live, NOT_LIVE_YET),
        (went_live_since, NEWER),
    ],
    ids=["declined", "dropped", "discarded", "never tested", "went live"],
)
async def test_a_change_that_ended_any_other_way_is_offered_no_fix(
    fix_lab: FixLab, end: Callable[[FixLab, str], Awaitable[None]], words: str
):
    """Test 7. Only a change that ended as "The test run didn't pass" is fixed."""
    use_case_id = await stopped_in_the_change(fix_lab)
    await end(fix_lab, use_case_id)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not) == (False, words)
    assert (await fix_lab.ask(status=409))["detail"] == words
    assert fix_lab.runtime.started == []


@pytest.mark.parametrize("state", ["moved", "tested"])
async def test_a_change_whose_deploy_is_still_on_its_way_is_asked_to_wait(
    fix_lab: FixLab, state: str
):
    """The Fable review of D4, m4. The test run failed, but the change's deploy hasn't settled
    it as "The test run didn't pass" yet. For those seconds the run page says to wait, never to
    change it through a sandbox copy, which it would take back a moment later."""
    await stopped_in_the_change(fix_lab)
    await deploy_ended(fix_lab, state)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not, offer.instead) == (False, STILL_ENDING, None)
    assert STILL_ENDING == "Its test run is still ending. Try again in a moment."
    assert (await fix_lab.ask(status=409))["detail"] == STILL_ENDING
    assert fix_lab.runtime.started == []

    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.deploys SET state = 'test_failed' WHERE deploy_id = %s",
            (CHANGE_DEPLOY,),
        )
        await uow.conn.execute(
            "UPDATE builder.changes SET test_failed_at = %s WHERE change_id = %s",
            (uow.now, CHANGE),
        )
    assert (await fix_lab.fixes.offer(RUN)).can, "once it settled, the fix is offered"


async def test_a_run_that_ran_another_version_than_the_change_s_deploy_wrote_is_refused(
    fix_lab: FixLab,
):
    """The run is the change's deploy's test run by its id, but n8n ran another version: one
    someone saved over the draft in n8n's editor."""
    use_case_id = await fix_lab.set_up()
    await change_failed_its_test_run(fix_lab, use_case_id)
    await fix_lab.stop(use_case_id, ran="v-edited")

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not) == (False, NOT_LIVE_YET)


async def test_a_change_whose_version_holds_a_key_gets_the_read_back_refusal(fix_lab: FixLab):
    """The 5 Dec rules hold for the change's read-back: a key in it gets the general refusal."""

    def with_a_key(copy: dict[str, Any]) -> None:
        [propose] = [n for n in copy["nodes"] if n["name"] == PROPOSE]
        propose["parameters"]["authorization"] = "Bearer ghp_" + "a" * 36

    await stopped_in_the_change(fix_lab, with_a_key)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not) == (False, NOT_HELD)


# Test 8: a version that isn't live


@pytest.mark.parametrize("message", [VERSION_NOT_DEPLOYED, OLD_VERSION_NOT_DEPLOYED])
async def test_a_stop_because_the_version_isn_t_live_says_so(fix_lab: FixLab, message: str):
    """Test 8 (W16d, follow-up 8). The cause is which version ran, not a block, so the offer
    says so in the run page's own words, never the general refusal. The run's next step says
    what to do."""
    stop = RunFailedData.model_validate(
        {"stage": "pending", "reason": "SafetyDenied", "retryable": False, "message": message}
    )
    await fix_lab.set_up_and_stop(failed=stop)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_DEPLOYED, None)
    assert NOT_DEPLOYED == "This version isn’t live, so a fix can’t help."
    assert offer.why_not != NOT_IN_THE_WORKFLOW
    assert (await fix_lab.ask(status=409))["detail"] == NOT_DEPLOYED
    assert fix_lab.runtime.started == []
