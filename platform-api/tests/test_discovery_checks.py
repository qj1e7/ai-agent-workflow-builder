"""The same decision is used for a typed answer, a helper choice and endorsement."""

import pytest

from platform_api.builder.discovery_checks import (
    Bindings,
    Checked,
    draft_body,
    draft_words,
    facts,
    next_gap,
)
from platform_api.orchestration import REPO_INPUT, VERSION_CHECKER_ID, DiscoveryPlan

SUBJECT = "Kubernetes"
REPO = "kubernetes/kubernetes"
ZONE = "Asia/Singapore"
NEW = DiscoveryPlan(kind="release", request="Check Kubernetes releases.", subject=SUBJECT)
FULL = NEW.model_copy(
    update={"outcome": "ticket", "project": "KAN", "ask": True, "day": "weekdays", "at": "09:00"}
)
BOUND = Bindings(
    zone=ZONE,
    name="Kubernetes release check",
    repository=REPO,
    repository_id=42,
    project="KAN",
    project_name="Kanban",
    agent_version=1,
    deployment="always_ask",
)
FOUND = Checked(BOUND)


def field(plan: DiscoveryPlan, checked: Checked = FOUND, allow: bool = False) -> str | None:
    gap = next_gap(plan, checked, allow)
    return gap.field if gap else None


def test_one_logical_gap_never_assumes_a_ticket_or_a_project():
    assert field(NEW) == "outcome"
    assert field(NEW.model_copy(update={"outcome": "ticket"})) == "project"
    assert field(FULL.model_copy(update={"ask": None})) == "approval"
    assert field(FULL, Checked(BOUND.model_copy(update={"repository_id": None}))) == "source"
    assert field(FULL, Checked(BOUND.model_copy(update={"project": None}))) == "project"
    assert field(FULL) is None


@pytest.mark.parametrize(
    ("day", "at", "ambiguous", "expected"),
    [
        (None, "09:00", None, "schedule"),
        ("weekly", "09:00", None, "schedule"),
        ("monday", None, None, "schedule"),
        ("weekdays", None, "9", "half"),
        ("every_day", "09:12", None, "schedule"),
        ("sunday", "00:00", None, None),
        ("manual", None, None, None),
    ],
)
def test_timing_is_never_rounded_or_invented(day, at, ambiguous, expected):
    plan = FULL.model_copy(update={"day": day, "at": at, "ambiguous_time": ambiguous})
    assert field(plan) == expected


def test_never_silently_drops_a_request_or_relaxes_a_negative():
    assert field(FULL.model_copy(update={"issues": {"filter": "Major releases only."}})) == "filter"
    assert field(FULL.model_copy(update={"no_jira": True})) == "conflict"
    no_posts = FULL.model_copy(update={"no_teams": True})
    assert field(no_posts.model_copy(update={"day": None, "at": None})) == "schedule"
    assert field(no_posts.model_copy(update={"project": None})) == "project"
    assert field(no_posts) == "notice"
    assert field(no_posts, allow=True) is None
    assert field(no_posts.model_copy(update={"outcome": "both"}), allow=True) == "conflict"
    assert field(no_posts.model_copy(update={"ask": False})) is None
    visible = {f.field: f.value for f in facts(no_posts, BOUND, True)}
    assert "approval" in visible["notice"].lower()
    assert "no" in visible["notice"].lower()


@pytest.mark.parametrize("outcome", ["notify", "both"])
def test_unverified_notice_graphs_do_not_turn_into_ticket_only_or_a_general_draft(outcome):
    plan = FULL.model_copy(update={"outcome": outcome, "team_channel": True, "after_ticket": True})
    gap = next_gap(plan, FOUND, False)
    assert gap and gap.blocked
    with pytest.raises(ValueError):
        draft_body(plan, BOUND)
    with pytest.raises(ValueError):
        draft_words(plan, BOUND)


def test_built_in_payload_and_review_come_from_the_same_checked_fields():
    body = draft_body(FULL, BOUND)
    assert body.name == BOUND.name
    assert len(body.agents) == 1
    assert body.agents[0].card_id == VERSION_CHECKER_ID
    assert body.agents[0].values == {REPO_INPUT: REPO, "Jira project": "KAN"}
    assert body.schedule and (body.schedule.day, body.schedule.at) == ("weekdays", "09:00")
    assert body.ask_before_writes
    rows = {f.field: f.value for f in facts(FULL, BOUND, False)}
    assert REPO in rows["source"]
    assert "KAN" in rows["project"]
    assert "09:00" in rows["schedule"] and ZONE in rows["schedule"]
    assert "Teams" in rows["approval"]
    assert "no" in rows["quiet"].lower()
    manual = FULL.model_copy(update={"day": "manual", "at": None, "ask": False})
    assert draft_body(manual, BOUND).schedule is None
    assert not draft_body(manual, BOUND).ask_before_writes


def test_reminder_uses_the_existing_literal_handoff_and_preserves_approval():
    reminder = FULL.model_copy(
        update={"kind": "reminder", "subject": None, "title": "Duty rota", "details": "Call Pat"}
    )
    assert field(reminder) is None
    assert draft_words(reminder, BOUND) == (
        "Every weekday at 09:00 Singapore time, create one reminder ticket in Jira project KAN. "
        "Call it Duty rota. Details: Call Pat. Ask an Approver before creating it."
    )
    assert field(reminder.model_copy(update={"title": None})) == "title"
    assert field(reminder.model_copy(update={"title": "={{ $json.secret }}"})) == "title"
    assert field(reminder.model_copy(update={"day": "manual"})) == "schedule"
    assert field(reminder.model_copy(update={"details": "X" * 201})) == "details"


def test_general_draft_shows_the_request_and_limits_before_the_drafter_starts():
    plan = DiscoveryPlan(kind="general", request="Prepare a report on unresolved issues.")
    assert field(plan) == "schedule"
    plan = plan.model_copy(
        update={"day": "manual", "request": plan.request + " Only run it manually."}
    )
    assert field(plan) is None
    words = draft_words(plan, BOUND)
    assert plan.request in words and "manual" in words.lower()
    rows = {f.field: f.value for f in facts(plan, BOUND, False)}
    assert plan.request in rows["request"]
    assert "settings" in rows["limits"].lower()
