"""Team defaults (DG14): copied into a draft's plan when it is made, as guesses the card shows,
and read by nothing at run time. Admins change them with no approval, and each change is kept
with who made it. A run time is never filled from a default."""

from typing import Any

import pytest

from platform_api.builder.drafted_settings import (
    ANY_APPROVER,
    APPROVERS,
    TWO_APPROVERS,
    Source,
    as_read_back,
    counted,
)
from platform_api.builder.team_defaults import DefaultKey, NotAnAdmin, copied_into
from platform_api.db import Database
from platform_api.orchestration import TYPE_OF, DrafterFacts, WorkflowPlan, guarded_by_asks
from tests.support import ALICE
from tests.test_checks_before_deploy import PlacesLab, places_lab
from tests.test_drafted_layout import hacker_news, release_check
from tests.test_drafted_workflows import Lab, drafted, without_an_ask

pytestmark = pytest.mark.anyio

__all__ = ["places_lab"]

FACTS = DrafterFacts(jira_projects=["MOCK", "SUP"], jira_writes=["MOCK"])


def needing(plan: WorkflowPlan, *ids: str) -> WorkflowPlan:
    settings = [
        s.model_copy(update={"value": None, "mark": "needed"}) if s.id in ids else s
        for s in plan.settings
    ]
    return plan.model_copy(update={"settings": settings})


def test_a_default_fills_a_needed_project_as_a_guess_and_never_a_run_time():
    plan = needing(release_check(), "jira_project", "run_time")

    copied, sources = copied_into(plan, {}, {"jira_project": "MOCK", "approvers": None}, FACTS)

    by_id = {s.id: s for s in copied.settings}
    assert (by_id["jira_project"].value, by_id["jira_project"].mark) == ("MOCK", "guessed")
    assert (by_id["run_time"].value, by_id["run_time"].mark) == (None, "needed")
    assert sources == {"jira_project": Source("MOCK", "default", None)}


def test_a_change_lands_only_in_a_project_of_the_team_s_own():
    plan = needing(release_check(), "jira_project")

    copied, sources = copied_into(plan, {}, {"jira_project": "SUP", "approvers": None}, FACTS)

    assert next(s for s in copied.settings if s.id == "jira_project").mark == "needed"
    assert sources == {}


def test_who_approves_fills_the_approvers_of_a_write_through_our_blocks():
    defaults: dict[DefaultKey, str | None] = {"jira_project": None, "approvers": ANY_APPROVER}

    _, sources = copied_into(release_check(), {}, defaults, FACTS)
    _, given = copied_into(
        release_check(), {APPROVERS: Source(ANY_APPROVER, "chose", None)}, defaults, FACTS
    )

    assert sources == {APPROVERS: Source(ANY_APPROVER, "default", None)}
    assert given == {}


async def change(lab: PlacesLab, user: str, key: str, value: str | None) -> Any:
    return await lab.lab.call(
        user, "PUT", f"/api/v1/settings/team-defaults/{key}", {"value": value}
    )


async def test_an_admin_changes_a_default_and_it_is_kept_with_who(places_lab: PlacesLab):
    read = await places_lab.lab.call("carol", "GET", "/api/v1/settings/team-defaults")
    assert read.status_code == 200, read.text
    rows = {row["key"]: row for row in read.json()["rows"]}
    assert rows["jira_project"]["value"] == "MOCK"
    assert rows["jira_project"]["choices"][1] == {"value": "SUP", "label": "SUP, Support"}
    assert rows["approvers"]["value"] is None
    assert (rows["time_zone"]["can_change"], rows["teams_channel"]["can_change"]) == (False, False)
    channel = rows["teams_channel"]
    assert (channel["value"], channel["words"]) == (
        "The team’s channel",
        "Workflows post to one Teams channel, so there is nothing to pick yet.",
    ), "walk Z1, W4: the value says what the line says, never Ask each time"
    assert read.json()["you_can_change"] is False

    changed = await change(places_lab, "alice", "jira_project", "SUP")

    assert changed.status_code == 200, changed.text
    assert changed.json()["changes"][0]["summary"] == "Alice set the Jira project to SUP."
    asked = await change(places_lab, "bob", "jira_project", None)
    assert asked.json()["changes"][0]["summary"] == "Bob set the Jira project to Ask each time."


async def test_picking_the_value_a_default_already_has_logs_no_change(places_lab: PlacesLab):
    first = await change(places_lab, "alice", "jira_project", "SUP")
    again = await change(places_lab, "alice", "jira_project", "SUP")

    assert again.status_code == 200, again.text
    assert again.json()["changes"] == first.json()["changes"]
    asked = await change(places_lab, "alice", "jira_project", None)
    still = await change(places_lab, "alice", "jira_project", None)
    assert still.json()["changes"] == asked.json()["changes"]


async def test_an_operator_only_reads_and_a_value_must_be_a_choice(places_lab: PlacesLab):
    assert (await change(places_lab, "carol", "approvers", ANY_APPROVER)).status_code == 403
    refused = await change(places_lab, "alice", "jira_project", "NOPE")
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Pick one of the choices, or Ask each time.",
    )
    assert (await change(places_lab, "alice", "time_zone", "UTC")).status_code == 422


async def test_the_seed_adds_only_what_is_missing(places_lab: PlacesLab):
    await change(places_lab, "alice", "jira_project", "OPS")

    await places_lab.defaults.seed("MOCK")

    assert await places_lab.defaults.values() == {
        "jira_project": "OPS",
        "approvers": None,
        "ask_above": "20",
    }


async def test_a_new_draft_shows_the_defaults_as_guesses_and_asks_the_time(
    places_lab: PlacesLab,
):
    lab = places_lab.lab
    await change(places_lab, "alice", "approvers", ANY_APPROVER)
    lab.drafter.answers = [drafted(needing(release_check(), "jira_project", "run_time"))]

    view = await lab.start(answered=False)

    settings = {s["id"]: s for s in view["settings"]}
    project, approvers = settings["jira_project"], settings[APPROVERS]
    assert (project["value"], project["mark"], project["how"]) == ("MOCK", "guessed", "default")
    assert project["said"] == "From your team’s defaults"
    assert (approvers["mark"], approvers["how"]) == ("guessed", "default")
    assert settings["run_time"]["mark"] == "needed"
    assert view["question"] == "run_time"


async def test_a_default_changed_later_changes_no_draft_already_made(places_lab: PlacesLab):
    lab = places_lab.lab
    lab.drafter.answers = [drafted(needing(release_check(), "jira_project"))]
    view = await lab.start()

    await change(places_lab, "alice", "jira_project", "SUP")
    await change(places_lab, "alice", "approvers", ANY_APPROVER)
    read = await lab.read(view["drafted_id"])

    project = next(s for s in read["settings"] if s["id"] == "jira_project")
    assert (project["value"], project["how"]) == ("MOCK", "default")
    approvers = next(s for s in read["settings"] if s["id"] == APPROVERS)
    assert approvers["how"] == "chose"


TWO: dict[DefaultKey, str | None] = {"jira_project": None, "approvers": TWO_APPROVERS}


def steps(plan: WorkflowPlan) -> list[object]:
    return [b.parameters.get("approvers") for b in plan.blocks if b.type == TYPE_OF["ask"]]


def asking_two(plan: WorkflowPlan) -> WorkflowPlan:
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, "approvers": 2}})
        if b.type == TYPE_OF["ask"]
        else b
        for b in plan.blocks
    ]
    return plan.model_copy(update={"blocks": blocks})


def test_two_approvers_is_copied_as_the_count_of_each_ask_an_approver_step():
    """DG15: a guess the card shows, laid out as the step's Approvers setting (DG-ASK)."""
    plan, sources = copied_into(release_check(), {}, TWO, FACTS)

    assert sources == {APPROVERS: Source(TWO_APPROVERS, "default", None)}
    assert steps(plan) == [None], "the plan keeps the step as the drafter wrote it"
    assert steps(counted(plan, sources)) == [2], "and it is laid out asking two"


@pytest.mark.parametrize("who", [ANY_APPROVER, TWO_APPROVERS])
def test_a_default_never_supplies_approvers_for_a_step_that_is_absent(who: str):
    _, sources = copied_into(without_an_ask(), {}, {"jira_project": None, "approvers": who}, FACTS)
    assert sources == {}
    _, sources = copied_into(hacker_news(), {}, TWO, FACTS)

    assert sources == {}


def test_a_step_is_never_laid_out_with_fewer_approvers_than_the_plan_gives_it():
    any_approver = {APPROVERS: Source(ANY_APPROVER, "chose", None)}

    assert steps(counted(asking_two(release_check()), any_approver)) == [2]
    assert steps(counted(release_check(), any_approver)) == [None]
    assert steps(counted(release_check(), {})) == [None]


def test_a_step_a_person_lowered_in_n8n_stays_lowered_and_the_card_asks_again():
    two = {
        APPROVERS: Source(TWO_APPROVERS, "default", None),
        "repository": Source("x/y", "n8n", None),
    }

    assert as_read_back(release_check(), two) == {"repository": two["repository"]}
    assert as_read_back(asking_two(release_check()), two) == two


async def test_two_approvers_is_a_default_an_admin_sets_and_it_is_kept_with_who(
    places_lab: PlacesLab,
):
    read = await places_lab.lab.call("alice", "GET", "/api/v1/settings/team-defaults")
    rows = {row["key"]: row for row in read.json()["rows"]}
    assert rows["approvers"]["choices"] == [
        {"value": ANY_APPROVER, "label": ANY_APPROVER},
        {"value": TWO_APPROVERS, "label": TWO_APPROVERS},
    ]

    changed = await change(places_lab, "alice", "approvers", TWO_APPROVERS)

    assert changed.status_code == 200, changed.text
    assert changed.json()["changes"][0]["summary"] == (
        "Alice set who approves to 2 Approvers, one after the other."
    )
    assert await places_lab.defaults.values() == {
        "jira_project": "MOCK",
        "approvers": TWO_APPROVERS,
        "ask_above": "20",
    }


async def test_a_new_draft_asks_two_approvers_at_its_step_as_a_guess_it_can_change(
    places_lab: PlacesLab,
):
    lab = places_lab.lab
    await change(places_lab, "alice", "approvers", TWO_APPROVERS)

    view = await lab.start()

    approvers = next(s for s in view["settings"] if s["id"] == APPROVERS)
    assert (approvers["value"], approvers["mark"], approvers["how"]) == (
        TWO_APPROVERS,
        "guessed",
        "default",
    )
    assert approvers["said"] == "From your team’s defaults"
    assert [c["value"] for c in approvers["choices"]] == [ANY_APPROVER, TWO_APPROVERS]
    assert (
        "Waits for two Approvers on each run, one after the other, who decide in the Portal."
        in str(view["report"])
    )
    assert [g.approvers for g in guarded_by_asks(await stored(lab, view))] == [2]

    back = await lab.answer(view, APPROVERS, choice=ANY_APPROVER)

    approvers = next(s for s in back["settings"] if s["id"] == APPROVERS)
    assert (approvers["value"], approvers["mark"], approvers["how"]) == (
        ANY_APPROVER,
        "filled",
        "chose",
    )
    assert [g.approvers for g in guarded_by_asks(await stored(lab, back))] == [1]


async def stored(lab: Lab, view: dict[str, Any]) -> dict[str, Any]:
    """The laid-out document of the revision the view shows."""
    async with lab.db.connection("builder") as conn:
        row = await (
            await conn.execute(
                "SELECT document FROM builder.drafted_revisions"
                " WHERE drafted_id = %s AND revision = %s",
                (view["drafted_id"], view["revision"]),
            )
        ).fetchone()
    assert row is not None
    return row["document"]


def test_the_filled_in_line_does_not_repeat_the_tab_s_lead():
    """W16h B10: the tab's intro says each default shows on the draft as a guess you can change,
    so a default's own line doesn't say it again."""
    from platform_api.builder.team_defaults_http import FILLED_IN

    assert FILLED_IN == "Filled in on every new draft."


async def test_an_admin_whose_role_ended_before_the_write_cannot_change_a_default(
    places_lab: PlacesLab, db: Database
):
    """The roles are read again at the moment of writing, not as the request came in (ADR
    0069): Alice's request read her as an Admin, and her role ended before the write."""
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_admin = false WHERE id = 'alice'"
        )
    defaults = places_lab.defaults
    before = await defaults.values()
    assert await defaults.change("approvers", TWO_APPROVERS, ALICE) == NotAnAdmin()
    assert await defaults.values() == before
