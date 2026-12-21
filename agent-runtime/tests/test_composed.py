"""The composed request (ADR 0083, decisions 3 and 5): code builds the whole request from the
task before and a follow-up that changes one of its fields, and leaves every other word as it
was. A follow-up that is anything else is not composed."""

import pytest

from agent_runtime.composed import COMPOSED_LIMIT, composed_request
from agent_runtime.contract import AnswerRequest, PreviousTurn
from agent_runtime.contracts import answer_request
from agent_runtime.task_state import task_state

KAN_TASK = (
    "Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams."
)
DAILY_TASK = "Every day at 8am, list the open bugs in KAN in one new ticket in KAN."
MONDAY_TASK = "Every Monday at 9am, list last week's new bugs in KAN in one ticket."


def composed(before: str, now: str, kind: str = "setup_card") -> str | None:
    request = AnswerRequest(
        task=now,
        model=answer_request().model,
        previous=PreviousTurn(request=before, kind=kind),
    )
    with task_state(True):
        found = composed_request(request)
    return None if found is None else found.request


@pytest.mark.parametrize(
    ("before", "now", "whole"),
    [
        (KAN_TASK, "Call it Weekly review.", f"{KAN_TASK} Call it Weekly review."),
        (
            f"{KAN_TASK} Call it Weekly review.",
            "Name it KAN digest",
            f"{KAN_TASK} Name it KAN digest.",
        ),
        (
            DAILY_TASK,
            "Actually, Fridays at 9 am Singapore time.",
            "Fridays at 9 am Singapore time, list the open bugs in KAN in one new ticket in KAN.",
        ),
        (
            "Fridays at 9 am Singapore time, list the open bugs in KAN in one new ticket in KAN.",
            "No, Mondays. Keep everything else.",
            "Mondays at 9 am Singapore time, list the open bugs in KAN in one new ticket in KAN.",
        ),
        (
            MONDAY_TASK,
            "Make it 10 am instead",
            "Every Monday at 10 am, list last week's new bugs in KAN in one ticket.",
        ),
        (
            MONDAY_TASK,
            "every Friday",
            "Every Friday at 9am, list last week's new bugs in KAN in one ticket.",
        ),
        (
            "List the open bugs in KAN in one new ticket in KAN.",
            "Every Monday at 9am",
            "List the open bugs in KAN in one new ticket in KAN. Every Monday at 9am.",
        ),
        (
            KAN_TASK,
            "Make it every Monday at 9am",
            "Draft one Jira ticket for KAN. Every Monday at 9am. Ask before creating it. Never "
            "post to Teams.",
        ),
        (
            DAILY_TASK,
            "Manual only",
            "List the open bugs in KAN in one new ticket in KAN. Manual only.",
        ),
        (MONDAY_TASK, "In OPS instead", MONDAY_TASK.replace("KAN", "OPS")),
        (
            "Every Monday at 9am, list the bugs in KAN linked to KAN-12 in one ticket.",
            "Use OPS",
            "Every Monday at 9am, list the bugs in OPS linked to KAN-12 in one ticket.",
        ),
        (
            "Every Monday at 9am, list last week's new bugs in one ticket.",
            "MOCK",
            "Every Monday at 9am, list last week's new bugs in one ticket. Put it in MOCK.",
        ),
        (MONDAY_TASK, "And never post to Teams", f"{MONDAY_TASK} Never post to Teams."),
        (KAN_TASK, "Never post to Teams. Keep the rest.", KAN_TASK),
    ],
)
def test_a_follow_up_changes_only_the_fields_it_names(
    before: str, now: str, whole: str | None
) -> None:
    assert composed(before, now) == whole


@pytest.mark.parametrize(
    "now",
    [
        "What can it do?",
        "Could this make a Jira ticket when I ask?",
        "Every Monday at 9am, list the new bugs in OPS in one ticket.",
        "Also email me the list",
        "yes",
        "Keep everything else.",
        "Mondays and Fridays",
        "The second one.",
        "open bugs in KAN",
    ],
)
def test_anything_but_a_change_to_the_fields_is_not_composed(now: str) -> None:
    """A question, a new task, a part it can't do, a bare yes and a change that names two days
    get today's answer."""
    assert composed(MONDAY_TASK, now) is None


@pytest.mark.parametrize("kind", ["setup_card", "part", "cant", "reply_clarify"])
def test_a_card_a_cant_or_the_planners_own_question_is_followed(kind: str) -> None:
    assert composed(MONDAY_TASK, "Call it Bug list", kind) == f"{MONDAY_TASK} Call it Bug list."


@pytest.mark.parametrize("kind", ["question", "refused", "watchlist", "which_software", "edit"])
def test_any_other_answer_before_is_not_followed(kind: str) -> None:
    """A question answered, a refusal, a watch offer or a change to a saved workflow holds no
    task to change."""
    assert composed(MONDAY_TASK, "Call it Bug list", kind) is None


@pytest.mark.parametrize("kind", ["cant", "reply_clarify"])
def test_a_question_before_a_cant_or_a_clarify_is_no_task_to_change(kind: str) -> None:
    assert composed("Can it email the team?", "Call it Bug list", kind) is None
    assert composed(MONDAY_TASK, "Call it Bug list", kind) == f"{MONDAY_TASK} Call it Bug list."


def test_a_task_that_names_two_projects_or_two_schedules_is_not_guessed() -> None:
    two_projects = "Every Monday at 9am, copy the new bugs in KAN into one ticket in OPS."
    assert composed(two_projects, "Use MOCK") is None
    two_times = "Every Monday at 9am list the new bugs, and every Friday at 5pm list the old ones."
    assert composed(two_times, "Make it 10 am instead") is None


def test_the_follow_up_before_is_no_task_to_change() -> None:
    """When the request before is itself only a change, as when a client sent the follow-up it
    typed rather than the request composed for it, nothing is composed."""
    assert composed("Call it Weekly review.", "No, Mondays.") is None


def test_a_composed_request_is_never_longer_than_a_typed_one() -> None:
    long_task = f"{DAILY_TASK} Note: {'x' * (COMPOSED_LIMIT - len(DAILY_TASK) - 10)}"
    assert composed(long_task, "Call it Bug list") is None
