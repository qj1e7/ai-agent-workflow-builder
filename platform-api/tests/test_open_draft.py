"""What the Planner is told about the drafted workflow open for a change, for a question about it
(C04). Every word comes from the draft and the approval control as the platform holds them."""

import json

import pytest

from platform_api.builder.drafted_views import DraftedWorkflowView
from platform_api.builder.open_draft import ADMIN_CHOOSES, draft_fact
from tests.support import FIXTURES


def drafted(name: str) -> DraftedWorkflowView:
    path = FIXTURES / "builder" / f"drafted.{name}.json"
    return DraftedWorkflowView.model_validate(json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("ready", "One Approver who did not make or change it must sign off in the app"),
        ("two-approvers", "2 different Approvers who did not make or change it"),
        ("too-few-approvers", "There aren’t enough eligible Approvers"),
        ("reads-only", "Under Ask by risk, this version only reads and reports"),
        ("approval-off", "Approval is off, so Deploy to live puts it live with no Approver."),
        ("waiting", "A deploy approval request is waiting for 1 Approver"),
    ],
)
def test_who_approves_is_said_from_the_draft_and_the_approval_control(name: str, says: str):
    fact = draft_fact(drafted(name))
    assert says in fact.approval
    assert "one after the other" not in fact.approval or "2 different" in fact.approval


def test_how_approval_works_is_an_admin_s_choice_said_beside_any_press():
    assert ADMIN_CHOOSES in draft_fact(drafted("ready")).approval


def test_a_draft_is_not_live_and_says_what_it_does_in_its_card_s_words():
    view = drafted("ready")
    fact = draft_fact(view)
    assert (fact.name, fact.state, fact.revision, fact.live) == (
        view.name,
        "Draft",
        view.revision,
        False,
    )
    assert view.report is not None
    assert fact.what_it_does == "".join(s.text for s in view.report.in_short).strip()
    # “Does” covers reads and posts. Omitting “Changes” can hide a Jira write.
    checked = [
        "".join(s.text for s in row.said)
        for row in view.report.glance
        if row.label in {"Does", "Changes"}
    ]
    assert fact.checked_effects is not None
    assert fact.checked_effects == " ".join(" ".join(checked).split())
    assert "create Jira tickets in MOCK" in fact.checked_effects


def test_a_draft_still_drafting_has_no_words_for_what_it_does_yet():
    fact = draft_fact(drafted("drafting"))
    assert (fact.state, fact.what_it_does, fact.checked_effects) == ("Still drafting", None, None)


def test_a_deployed_one_is_live():
    assert draft_fact(drafted("deployed")).live is True


def test_only_the_current_question_and_single_filled_schedule_are_exposed():
    view = drafted("ready")
    schedule = next(s for s in view.settings if s.kind == "run_time")
    assert draft_fact(view).next_question is None
    assert draft_fact(view).schedule == schedule.value
    for mark in ("needed", "guessed"):
        edited = view.model_copy(
            update={
                "settings": [schedule.model_copy(update={"mark": mark})],
                "question": schedule.id,
            }
        )
        assert draft_fact(edited).schedule is None
        assert draft_fact(edited).next_question == schedule.question
    for settings in ([schedule, schedule], [schedule.model_copy(update={"value": "x" * 201})]):
        assert draft_fact(view.model_copy(update={"settings": settings})).schedule is None
