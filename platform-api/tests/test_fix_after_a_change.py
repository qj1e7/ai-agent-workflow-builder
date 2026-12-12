"""Fix it for me on the version a run ran, whichever way it reached live (walk 8, major 2). A fix
starts from that version's own plan: the drafted revision it was set up from, a change made
through a sandbox copy, read back against the version it was made from, a fix, or a Planner
layout read back from its own document. A version the platform never held is still refused."""

from typing import Any

import pytest

from platform_api.builder.cards import VERSION_CHECKER_ID
from platform_api.builder.changes import candidate_of
from platform_api.builder.drafted_workflows import WHY_NOT
from platform_api.builder.fixes import NOT_HELD
from platform_api.builder.layout import START, lay_out
from platform_api.builder.versions import (
    Held,
    Made,
    Publication,
    ScheduleChange,
    add_version,
    publish,
    run_digest,
)
from platform_api.db import json
from platform_api.orchestration import TYPE_OF, KnownOptions, sandbox_form, workflow_digest
from platform_api.orchestration.approvals import Refusal
from platform_api.shared import TEAM_TIME_ZONE, RunId, UserId
from tests.test_block_errors import expression_stop
from tests.test_drafted_workflows import Facts
from tests.test_fix_approval import (
    MOVED_FIELD,
    PROPOSE,
    RUN,
    FixLab,
    all_passed,
    fix_lab,
    fixed,
    workflow_digest_of,
)
from tests.test_layout import AGENT_CARDS

pytestmark = pytest.mark.anyio

__all__ = ["fix_lab"]

CAROLS_TITLE = "={{ 'Release ' + $json.release.tag }}"


async def document_of(fix_lab: FixLab, use_case_id: str, version: int) -> dict[str, Any]:
    async with fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT document FROM builder.use_case_versions"
                " WHERE use_case_id = %s AND version = %s",
                (use_case_id, version),
            )
        ).fetchone()
    assert row is not None
    return row["document"]


async def went_live(
    fix_lab: FixLab, use_case_id: str, document: dict[str, Any], made: Made, version: int
) -> None:
    """The version after `version - 1` goes live holding `document`, as the builder writes it."""
    async with fix_lab.db.transaction("builder") as uow:
        await add_version(
            uow,
            use_case_id,
            version - 1,
            version - 1,
            Held(f"v{version}", document, "can_run"),
            made,
            Publication(made.by, "portal"),
            (),
            f"v{version}",
        )


async def changed_through_a_copy(
    fix_lab: FixLab,
    use_case_id: str,
    *,
    live: bool = True,
    settings: dict[str, Any] | None = None,
    draws_from_start: bool = False,
) -> dict[str, Any]:
    """Carol changed the live workflow through a sandbox copy, and version 2 went live with
    her title on Propose a ticket (walk 8, NW2 version 2), as Done makes it from the copy, with
    any `settings` she set there, and with `draws_from_start` a Set block she wired from Start
    from the Portal. With `live` False the change itself never went live, though version 2
    holds its document."""
    base = await document_of(fix_lab, use_case_id, 1)
    copy = sandbox_form(base)
    [propose] = [n for n in copy["nodes"] if n["name"] == PROPOSE]
    propose["parameters"]["title"] = CAROLS_TITLE
    copy["settings"] = {**copy["settings"], **(settings or {})}
    if draws_from_start:
        copy["nodes"].append(
            {
                "id": "n-edit-fields",
                "name": "Edit Fields",
                "type": "n8n-nodes-base.set",
                "typeVersion": 3.4,
                "position": [0, 0],
                "parameters": {"assignments": {"assignments": []}, "options": {}},
            }
        )
        [starts] = copy["connections"][START]["main"]
        starts.append({"node": "Edit Fields", "type": "main", "index": 0})
    document = candidate_of(copy, base, {}, use_case_id)
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.changes (change_id, use_case_id, name, base_version,"
            " base_digest, opened_by, opened_at, copy_id, document, digest, grade, findings,"
            " read_back_at, live_at, live_version, test_run_id) VALUES ('chg_1', %s,"
            " 'Release check', 1, %s, 'carol', %s, 'copy', %s, %s, 'can_run', '[]', %s, %s, %s,"
            " %s)",
            (
                use_case_id,
                workflow_digest(base),
                uow.now,
                json(document),
                workflow_digest(document),
                uow.now,
                uow.now if live else None,
                2 if live else None,
                "run_01TRIED" if live else None,
            ),
        )
    await went_live(fix_lab, use_case_id, document, Made("changed", UserId("carol"), "page"), 2)
    return document


def title_of(plan: Any) -> object:
    return next(b for b in plan.blocks if b.name == PROPOSE).parameters["title"]


async def test_a_version_changed_through_a_sandbox_copy_is_offered_a_fix_from_its_own_plan(
    fix_lab: FixLab,
):
    """Walk 8, major 2: NW2 version 2 stopped at a fixable setting, and the offer said "Fix it
    for me works only for a workflow drafted here", since it compared with the set-up revision."""
    use_case_id = await fix_lab.set_up()
    await changed_through_a_copy(fix_lab, use_case_id)
    await fix_lab.stop(use_case_id, version=2)

    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (True, None)
    asked = await fix_lab.ask()

    assert title_of(fix_lab.stopped()) == CAROLS_TITLE, "the version the run ran"
    await fix_lab.proven()
    stored = await fix_lab.store()
    assert stored.status_code == 200, stored.text
    assert stored.json()["version"] == 3
    view = await fix_lab.view(asked["fix_id"])
    assert view["state"] == "drafting"


async def test_a_version_a_fix_made_is_offered_a_fix_from_the_fix_s_plan(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    first = await fix_lab.handed_in()
    async with fix_lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT use_case_id, document FROM builder.fixes WHERE fix_id = %s",
                (first["fix_id"],),
            )
        ).fetchone()
    assert row is not None
    use_case_id = row["use_case_id"]
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.fixes SET turned_on_at = %s WHERE fix_id = %s",
            (uow.now, first["fix_id"]),
        )
    await went_live(
        fix_lab, use_case_id, row["document"], Made("fixed", UserId("alice"), "page"), 2
    )
    again = RunId("run_01STOPPEDAGAIN")
    await fix_lab.stop(use_case_id, version=2, run=again)

    offer = await fix_lab.fixes.offer(again)
    assert (offer.can, offer.why_not) == (True, None)
    ran = await fix_lab.lab.drafted.version_plan(use_case_id, 2)
    assert ran is not None and title_of(ran.plan) == MOVED_FIELD, "the fixed version"


async def saved_at_five(fix_lab: FixLab, use_case_id: str, **settings: Any) -> None:
    """Alice's Save schedule moved version 1's Monday run to 17:00 as version 2, with any
    `settings` added."""
    document = await document_of(fix_lab, use_case_id, 1)
    [monday] = [n for n in document["nodes"] if n["name"] == "Every Monday"]
    monday["parameters"]["rule"]["interval"][0]["triggerAtHour"] = 17
    document["settings"] = {**document["settings"], **settings}
    async with fix_lab.db.transaction("builder") as uow:
        await publish(uow, use_case_id, 1, ScheduleChange(UserId("alice"), "page", None, None))
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET n8n_version_id = 'v2', document = %s,"
            " digest = %s, grade = 'can_run' WHERE use_case_id = %s AND version = 2",
            (json(document), run_digest(document), use_case_id),
        )


async def test_a_version_save_schedule_made_is_read_back_against_the_one_it_came_from(
    fix_lab: FixLab,
):
    use_case_id = await fix_lab.set_up()
    await saved_at_five(fix_lab, use_case_id)
    await fix_lab.stop(use_case_id, version=2)

    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (True, None)
    await fix_lab.ask()
    [run_time] = [s for s in fix_lab.stopped().settings if s.kind == "run_time"]
    assert run_time.value == "monday 17:00"


async def test_a_version_the_platform_never_held_is_still_refused_in_plain_words(
    fix_lab: FixLab,
):
    use_case_id = await fix_lab.set_up()
    document = await document_of(fix_lab, use_case_id, 1)
    [propose] = [n for n in document["nodes"] if n["name"] == PROPOSE]
    propose["parameters"]["title"] = CAROLS_TITLE
    await went_live(fix_lab, use_case_id, document, Made("published_in_n8n", None, None), 2)
    await fix_lab.stop(use_case_id, version=2)

    offer = await fix_lab.fixes.offer(RUN)

    assert (offer.can, offer.why_not, offer.instead) == (False, NOT_HELD, None)


async def test_a_version_kept_from_n8n_s_editor_is_refused_though_it_holds_the_set_up_s_document(
    fix_lab: FixLab,
):
    """The Fable review of W10b, minor 2: a version whose standing is never is refused before
    any document is matched, even one that holds the drafted revision's own document."""
    use_case_id = await fix_lab.set_up()
    document = await document_of(fix_lab, use_case_id, 1)
    await went_live(fix_lab, use_case_id, document, Made("published_in_n8n", None, None), 2)
    await fix_lab.stop(use_case_id, version=2)

    assert await fix_lab.lab.drafted.version_plan(use_case_id, 2) is None
    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (False, NOT_HELD)


async def test_a_fix_that_never_went_live_is_no_plan_of_a_version(fix_lab: FixLab):
    await fix_lab.set_up_and_stop()
    declined = await fix_lab.handed_in()
    async with fix_lab.db.transaction("builder") as uow:
        row = await (
            await uow.conn.execute(
                "UPDATE builder.fixes SET dropped_at = %s, dropped_why = 'declined'"
                " WHERE fix_id = %s RETURNING use_case_id, document",
                (uow.now, declined["fix_id"]),
            )
        ).fetchone()
    assert row is not None
    use_case_id = row["use_case_id"]
    await went_live(
        fix_lab, use_case_id, row["document"], Made("fixed", UserId("alice"), "page"), 2
    )

    assert await fix_lab.lab.drafted.version_plan(use_case_id, 2) is None


async def test_a_change_that_never_went_live_is_no_plan_of_a_version(fix_lab: FixLab):
    use_case_id = await fix_lab.set_up()
    await changed_through_a_copy(fix_lab, use_case_id, live=False)

    assert await fix_lab.lab.drafted.version_plan(use_case_id, 2) is None


async def planner_layout(fix_lab: FixLab, **settings: Any) -> str:
    """A workflow the Planner laid out from agent cards and deployed to live, with any
    `settings` added: no drafted workflow set it up."""
    use_case_id = "uc_01JB9CARDS"
    document = lay_out(AGENT_CARDS)
    document["settings"] = {**document["settings"], **settings}
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "INSERT INTO builder.use_cases (use_case_id, owner, created_at, current_version,"
            " left_out, draft, engine, n8n_workflow_id) VALUES (%s, 'alice', %s, 1, '{}', false,"
            " 'own', 'wf_cards')",
            (use_case_id, uow.now),
        )
        await uow.conn.execute(
            "INSERT INTO builder.use_case_versions (use_case_id, version, template, name,"
            " instruction, params, created_at, n8n_version_id, grade, document, digest)"
            " VALUES (%s, 1, 'agent_cards', %s, 'i', '{}', %s, 'v1', 'can_run', %s, 'dg1')",
            (use_case_id, AGENT_CARDS.name, uow.now, json(document)),
        )
    return use_case_id


async def test_a_planner_layout_is_offered_a_fix_from_its_own_document(fix_lab: FixLab):
    use_case_id = await planner_layout(fix_lab)
    fix_lab.records.stopped_at = "Sprint digest"
    stopped = await expression_stop({"name": "Sprint digest", "type": TYPE_OF["agent"]})
    await fix_lab.stop(use_case_id, stopped)

    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (True, None)
    await fix_lab.ask()

    plan = fix_lab.stopped()
    assert [b.name for b in plan.blocks][:3] == ["Mon 9:00", "Sprint digest", "Version checker"]
    async with fix_lab.db.connection("builder") as conn:
        row = await (await conn.execute("SELECT drafted_id, name FROM builder.fixes")).fetchone()
    assert row is not None and row["drafted_id"] is None
    ran = await fix_lab.lab.drafted.version_plan(use_case_id, 1)
    assert ran is not None and ran.made == "planner"
    laid = await fix_lab.lab.drafted.fix_laid(ran, plan, ran.sources)
    assert laid is not None
    [note] = [n for n in laid.document["nodes"] if n["type"] == "n8n-nodes-base.stickyNote"]
    assert "Laid out by the Planner." in note["parameters"]["content"]
    assert "Workflow drafter" not in note["parameters"]["content"]


CARD_INPUTS = {
    "crd_sprint_digest": {"Jira project": None, "Since": None},
    VERSION_CHECKER_ID: {"GitHub repository": None, "Jira project": None},
}


async def cards_known(facts: Facts) -> KnownOptions:
    """The team's lists with the Planner layout's two agent cards, and an input Since that the
    Sprint digest card takes too."""
    return KnownOptions(frozenset(CARD_INPUTS), facts.writes, CARD_INPUTS, {})


async def test_the_person_who_described_a_planner_layout_never_approves_its_fix(
    fix_lab: FixLab, monkeypatch: pytest.MonkeyPatch
):
    """The Fable review of W10b, minor 4 (P4): Alice described the workflow and the Planner
    laid it out, Bob turned it on, and Carol asked for the fix and pressed Deploy to live. The
    version names no author, so only the workflow's owner makes Alice a party. Dave, who had no
    part, decides."""
    monkeypatch.setattr(Facts, "known", cards_known)
    use_case_id = await planner_layout(fix_lab)
    async with fix_lab.db.transaction("builder") as uow:
        await uow.conn.execute(
            "UPDATE builder.use_case_versions SET published_by = 'bob', published_in = 'portal'"
            " WHERE use_case_id = %s AND version = 1",
            (use_case_id,),
        )
    fix_lab.records.stopped_at = "Sprint digest"
    stopped = await expression_stop({"name": "Sprint digest", "type": TYPE_OF["agent"]})
    await fix_lab.stop(use_case_id, stopped)
    asked = await fix_lab.ask(user="carol")
    plan = fix_lab.stopped()
    since = {"name": "Since", "value": "={{ $json.since }}"}
    blocks = [
        b.model_copy(
            update={
                "parameters": {
                    **b.parameters,
                    "inputs": {"input": [*b.parameters["inputs"]["input"], since]},
                }
            }
        )
        if b.name == "Sprint digest"
        else b
        for b in plan.blocks
    ]
    fixed = plan.model_copy(update={"blocks": blocks})
    await fix_lab.fixes.simulated_on(asked["fix_id"], fixed, all_passed(fixed))
    stored = await fix_lab.internal(
        "/revisions", {"version": fixed.model_dump(mode="json"), "cause": CAUSE_IN_THE_DIGEST}
    )
    assert stored.status_code == 200, stored.text
    assert (await fix_lab.propose(**stored.json())).json() == {"refused": None}
    pressed = await fix_lab.deploy(asked["fix_id"], "carol")
    assert pressed.status_code == 202, pressed.text
    approval_id = pressed.json()["approval_id"]

    state = await fix_lab.lab.approvals.latest(asked["fix_id"])
    assert state is not None and state.request.parties == {"alice", "bob", "carol"}
    page = await fix_lab.page(approval_id, user="alice")
    assert (page["you_can_decide"], page["why_not"]) == (False, WHY_NOT[Refusal.OWN_WORK])
    own = await fix_lab.decide(approval_id, "alice")
    assert (own.status_code, own.json()) == (403, {"detail": WHY_NOT[Refusal.OWN_WORK]})
    assert (await fix_lab.page(approval_id, user="dave"))["you_can_decide"] is True


async def test_a_version_laid_out_again_while_its_fix_starts_gives_no_fix(
    fix_lab: FixLab, monkeypatch: pytest.MonkeyPatch
):
    """The Fable review of W10b, minor 5: the plan is read before the fix's lock is held, and
    the version's document is rewritten in place meanwhile when n8n takes a deleted workflow
    back (moves._keep_restored, service._bring_back). Under the lock the start compares the
    document the version holds now with the one the plan was read from, and refuses."""
    await fix_lab.set_up_and_stop()
    read = fix_lab.lab.drafted.version_plan

    async def restored_meanwhile(use_case: str, version: int) -> Any:
        ran = await read(use_case, version)
        async with fix_lab.db.transaction("builder") as uow:
            await uow.conn.execute(
                "UPDATE builder.use_case_versions SET document = jsonb_set(document,"
                " '{settings,errorWorkflow}', '\"wfTakenBack\"') WHERE use_case_id = %s"
                " AND version = %s",
                (use_case, version),
            )
        return ran

    monkeypatch.setattr(fix_lab.lab.drafted, "version_plan", restored_meanwhile)

    refused = await fix_lab.ask(status=409)

    assert refused["detail"] == NOT_HELD
    assert fix_lab.runtime.started == []


CAUSE_IN_THE_DIGEST = {
    "failed_part": ["Sprint digest"],
    "system": None,
    "failure_kind": "changed_field",
    "detail": "since",
}


# A plan read back must lay out to the version's own document (the Fable review of W10b, minor 3)

OLDER_ORDER = {"executionOrder": "v0"}
"""n8n's older order for running blocks, set in n8n's editor. No plan holds it, so a read-back
loses it, and a fix laid out from the plan would run the blocks in the newer order."""
NEW_YORK = "America/New_York"
ANOTHER_ZONE = {"timezone": NEW_YORK}
"""A time zone that isn't the team's, as a version holds it once the team's time zone setting
moved since it went live. A fix keeps it (W10f, finding 3)."""


async def test_a_change_that_draws_a_wire_from_start_lays_out_to_its_document_again(
    fix_lab: FixLab,
):
    """Done keeps a wire drawn from Start from the Portal (W10b), and the plan read back from
    such a version lays it out again, so its fix starts from it."""
    use_case_id = await fix_lab.set_up()
    await changed_through_a_copy(fix_lab, use_case_id, draws_from_start=True)

    ran = await fix_lab.lab.drafted.version_plan(use_case_id, 2)

    assert ran is not None
    assert [(w.from_block, w.to_block) for w in ran.plan.wires if w.from_block == START] == [
        (START, "Edit Fields")
    ]


async def test_a_change_whose_plan_doesn_t_lay_out_to_its_document_gives_no_plan(
    fix_lab: FixLab,
):
    use_case_id = await fix_lab.set_up()
    await changed_through_a_copy(fix_lab, use_case_id, settings=OLDER_ORDER)

    assert await fix_lab.lab.drafted.version_plan(use_case_id, 2) is None


async def test_a_version_save_schedule_made_whose_plan_doesn_t_lay_out_to_it_gives_no_plan(
    fix_lab: FixLab,
):
    use_case_id = await fix_lab.set_up()
    await saved_at_five(fix_lab, use_case_id, **OLDER_ORDER)

    assert await fix_lab.lab.drafted.version_plan(use_case_id, 2) is None


async def test_a_planner_layout_whose_plan_doesn_t_lay_out_to_it_gives_no_plan(fix_lab: FixLab):
    use_case_id = await planner_layout(fix_lab, **OLDER_ORDER)

    assert await fix_lab.lab.drafted.version_plan(use_case_id, 1) is None


# A fix keeps the time zone of the version it fixes (W10f, finding 3)


async def fix_keeps_new_york(fix_lab: FixLab, use_case_id: str, version: int) -> None:
    """The version's plan, laid out as a fix of it, keeps New York, and passes the check."""
    ran = await fix_lab.lab.drafted.version_plan(use_case_id, version)
    assert ran is not None, "a version in another time zone gives its plan"
    laid = await fix_lab.lab.drafted.fix_laid(ran, ran.plan, ran.sources)
    assert laid is not None
    assert (laid.document["settings"]["timezone"], laid.grade) == (NEW_YORK, "can_run")


async def test_a_change_in_another_time_zone_gives_a_plan_whose_fix_keeps_it(fix_lab: FixLab):
    use_case_id = await fix_lab.set_up()
    await changed_through_a_copy(fix_lab, use_case_id, settings=ANOTHER_ZONE)

    await fix_keeps_new_york(fix_lab, use_case_id, 2)


async def test_a_version_save_schedule_made_in_another_time_zone_gives_a_plan_whose_fix_keeps_it(
    fix_lab: FixLab,
):
    use_case_id = await fix_lab.set_up()
    await saved_at_five(fix_lab, use_case_id, **ANOTHER_ZONE)

    await fix_keeps_new_york(fix_lab, use_case_id, 2)


async def test_a_planner_layout_in_another_time_zone_gives_a_plan_whose_fix_keeps_it(
    fix_lab: FixLab, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(Facts, "known", cards_known)
    use_case_id = await planner_layout(fix_lab, **ANOTHER_ZONE)

    await fix_keeps_new_york(fix_lab, use_case_id, 1)


async def test_a_fix_after_the_team_s_time_zone_moved_keeps_the_zone_the_workflow_runs_on(
    fix_lab: FixLab, monkeypatch: pytest.MonkeyPatch
):
    """The team's time zone setting moved to New York since the workflow went live on the old
    one. Its fix kept the drafted revision's plan and moved the workflow's runs to New York."""
    use_case_id = await fix_lab.set_up_and_stop()
    monkeypatch.setattr(fix_lab.lab.drafted, "_zone", NEW_YORK)

    ran = await fix_lab.lab.drafted.version_plan(use_case_id, 1)
    assert ran is not None
    laid = await fix_lab.lab.drafted.fix_laid(ran, fixed(ran.plan), ran.sources)

    assert laid is not None
    assert (laid.document["settings"]["timezone"], laid.grade) == (TEAM_TIME_ZONE.key, "can_run")


async def test_a_fix_of_a_version_in_another_time_zone_keeps_it_up_to_the_test_run(
    fix_lab: FixLab,
):
    """W10f, finding 3: the offer said "works only on a version the platform made or approved".
    Now the fix keeps New York, the Approver reads it as a risk note, approves that document by
    its digest, and the test run runs it."""
    use_case_id = await fix_lab.set_up()
    await changed_through_a_copy(fix_lab, use_case_id, settings=ANOTHER_ZONE)
    await fix_lab.stop(use_case_id, version=2)

    offer = await fix_lab.fixes.offer(RUN)
    assert (offer.can, offer.why_not) == (True, None)
    asked = await fix_lab.ask()
    await fix_lab.proven()
    stored = await fix_lab.store()
    assert stored.status_code == 200, stored.text
    assert (await fix_lab.propose(**stored.json())).json() == {"refused": None}
    pressed = await fix_lab.deploy(asked["fix_id"])
    assert pressed.status_code == 202, pressed.text
    approval_id = pressed.json()["approval_id"]

    page = await fix_lab.page(approval_id)
    assert page["report"]["grade"] == "can_run"
    assert [(f["rule"], f["clears"]) for f in page["report"]["flags"]] == [
        ("other_time_zone", "note")
    ]
    assert {c["check"]: c["passed"] for c in page["fix"]["checks"]}["safety_check"] is True
    yes = await fix_lab.decide(approval_id, "bob")
    assert yes.status_code == 201, yes.text
    await fix_lab.work()
    [tried] = fix_lab.tries.tried
    assert workflow_digest_of(tried) == page["digest"]
    assert tried["settings"]["timezone"] == NEW_YORK
