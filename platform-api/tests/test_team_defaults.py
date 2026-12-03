"""Team defaults (DG14): copied into a draft's plan when it is made, as guesses the card shows,
and read by nothing at run time. Operators change them with no approval, and each change is kept
with who made it. A run time is never filled from a default."""

from typing import Any

import pytest

from platform_api.builder.drafted_settings import ANY_APPROVER, APPROVERS, Source
from platform_api.builder.team_defaults import DefaultKey, copied_into
from platform_api.orchestration import DrafterFacts, WorkflowPlan
from tests.test_checks_before_deploy import PlacesLab, places_lab
from tests.test_drafted_layout import release_check
from tests.test_drafted_workflows import drafted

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


async def test_an_operator_changes_a_default_and_it_is_kept_with_who(places_lab: PlacesLab):
    read = await places_lab.lab.call("bob", "GET", "/api/v1/settings/team-defaults")
    assert read.status_code == 200, read.text
    rows = {row["key"]: row for row in read.json()["rows"]}
    assert rows["jira_project"]["value"] == "MOCK"
    assert rows["jira_project"]["choices"][1] == {"value": "SUP", "label": "SUP, Support"}
    assert rows["approvers"]["value"] is None
    assert (rows["time_zone"]["can_change"], rows["teams_channel"]["can_change"]) == (False, False)
    assert read.json()["you_can_change"] is False

    changed = await change(places_lab, "alice", "jira_project", "SUP")

    assert changed.status_code == 200, changed.text
    assert changed.json()["changes"][0]["summary"] == "Alice set the Jira project to SUP."
    asked = await change(places_lab, "carol", "jira_project", None)
    assert asked.json()["changes"][0]["summary"] == "Carol set the Jira project to Ask each time."


async def test_an_approver_only_reads_and_a_value_must_be_a_choice(places_lab: PlacesLab):
    assert (await change(places_lab, "bob", "approvers", ANY_APPROVER)).status_code == 403
    refused = await change(places_lab, "alice", "jira_project", "NOPE")
    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Pick one of the choices, or Ask each time.",
    )
    assert (await change(places_lab, "alice", "time_zone", "UTC")).status_code == 422


async def test_the_seed_adds_only_what_is_missing(places_lab: PlacesLab):
    await change(places_lab, "alice", "jira_project", "OPS")

    await places_lab.defaults.seed("MOCK")

    assert await places_lab.defaults.values() == {"jira_project": "OPS", "approvers": None}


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
    assert project["said"] == "From your team's defaults"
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
