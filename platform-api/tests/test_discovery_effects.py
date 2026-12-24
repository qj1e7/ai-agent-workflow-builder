"""Compare the first generated steps with the Operator’s reviewed request."""

from itertools import pairwise

import pytest

from platform_api.builder.discovery_effects import ReviewedEffects
from platform_api.orchestration import DiscoveryPlan, PlanBlock, WorkflowPlan
from tests.test_drafted_layout import block, hacker_news, release_check, setting, wire

ZONE = "Asia/Singapore"
GENERAL = DiscoveryPlan(kind="general", request="Check on Monday", day="monday", at="09:00")
REMINDER = GENERAL.model_copy(
    update={
        "kind": "reminder",
        "project": "OPS",
        "title": "Check incident queue",
        "details": "Report outstanding items",
        "ask": True,
    }
)


def reminder(ask: bool = True) -> WorkflowPlan:
    blocks = [
        block("When", "n8n-nodes-base.scheduleTrigger", 1.4, rule="<<run_time>>"),
        block(
            "Prepare",
            "CUSTOM.wabProposeChange",
            1,
            action="jira.create_ticket",
            place="<<jira_project>>",
            title=REMINDER.title,
            body=REMINDER.details,
        ),
    ]
    if ask:
        blocks.append(block("Allow", "CUSTOM.wabAskForYes", 1, approvers=1, askAbove=0))
    blocks.append(block("Create", "CUSTOM.wabMakeApprovedChanges", 1))
    return WorkflowPlan.model_validate(
        {
            "name": "Reminder",
            "blocks": blocks,
            "wires": [
                wire(a["name"], b["name"], "Yes", 1)
                if a["name"] == "Allow"
                else wire(a["name"], b["name"])
                for a, b in pairwise(blocks)
            ],
            "settings": [
                setting("run_time", "run_time", "monday 09:00", "When", "rule"),
                setting("jira_project", "jira_project", "OPS", "Prepare", "place"),
            ],
        }
    )


@pytest.mark.parametrize("ask", [True, False])
def test_reminder_matches_only_the_literal_recipe(ask: bool):
    review = ReviewedEffects.of(REMINDER.model_copy(update={"ask": ask}), ZONE, False)
    assert review.mismatch(reminder(ask), ZONE) is None
    assert review.mismatch(reminder(not ask), ZONE)
    assert review.mismatch(release_check(), ZONE)
    assert "Check incident queue" not in review.model_dump_json()
    assert "Report outstanding items" not in review.model_dump_json()


@pytest.mark.parametrize(
    "fault", ["project", "title", "description", "extra", "declined", "threshold", "bypass"]
)
def test_the_drafter_may_not_substitute_a_different_ticket_or_guard(fault: str):
    draft = reminder()
    match fault:
        case "project":
            draft.settings[1].value = "OTHER"
        case "title":
            draft.blocks[1].parameters["title"] = "Changed"
        case "description":
            draft.blocks[1].parameters["body"] = "Changed"
        case "extra":
            draft.blocks.append(
                PlanBlock.model_validate(block("Announce", "CUSTOM.wabTell", 1, where="channel"))
            )
        case "declined":
            draft.wires[-1].exit_index = 0
        case "threshold":
            draft.blocks[2].parameters["askAbove"] = 1
        case "bypass":
            draft.wires[0].to_block = "Create"
    assert ReviewedEffects.of(REMINDER, ZONE, False).mismatch(draft, ZONE)


def test_a_review_matches_the_trigger_and_its_setting_not_only_the_displayed_time():
    review = ReviewedEffects.of(GENERAL, ZONE, False)
    assert review.mismatch(release_check(), ZONE) is None
    assert review.mismatch(release_check(), "UTC")
    assert review.mismatch(release_check("friday 09:00"), ZONE)
    assert review.mismatch(release_check(None), ZONE)
    extra = release_check()
    extra.blocks.append(extra.blocks[0])
    assert review.mismatch(extra, ZONE)
    loose = release_check()
    loose.settings[0].fills[0].block = "Wrong step"
    assert review.mismatch(loose, ZONE)
    manual = GENERAL.model_copy(update={"day": "manual", "at": None})
    assert ReviewedEffects.of(manual, ZONE, False).mismatch(release_check(), ZONE)


def test_negative_constraints_include_the_notice_exception_but_never_a_channel_post():
    no_tickets = ReviewedEffects.of(GENERAL.model_copy(update={"no_jira": True}), ZONE, False)
    assert no_tickets.mismatch(release_check(), ZONE)
    no_posts = GENERAL.model_copy(update={"no_teams": True})
    assert ReviewedEffects.of(no_posts, ZONE, False).mismatch(release_check(), ZONE)
    specific = ReviewedEffects.of(no_posts, ZONE, True)
    assert specific.mismatch(release_check(), ZONE) is None
    assert specific.mismatch(hacker_news(), ZONE)
