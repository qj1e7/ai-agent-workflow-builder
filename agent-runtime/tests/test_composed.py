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


CLOSED_TICKETS = "Every Monday at 9am, list the closed tickets in KAN in one new ticket in KAN."
NOT_UPDATED = (
    "Every day at 8am, list the open bugs not updated for 5 days in KAN in one new ticket in KAN."
)
TWO_PLACES = "Every Monday at 9am, copy the new bugs in KAN into one ticket in OPS."


@pytest.mark.parametrize(
    ("before", "now", "whole"),
    [
        (DAILY_TASK, "Only bugs", DAILY_TASK),
        (
            CLOSED_TICKETS,
            "Only bugs",
            "Every Monday at 9am, list the closed bugs in KAN in one new ticket in KAN.",
        ),
        (DAILY_TASK, "Bugs and tasks", DAILY_TASK.replace("open bugs", "open bugs and tasks")),
        (
            DAILY_TASK,
            "Only bugs, tasks or stories",
            DAILY_TASK.replace("bugs", "bugs, tasks or stories", 1),
        ),
        (DAILY_TASK, "Closed ones instead", DAILY_TASK.replace("open", "closed")),
        (DAILY_TASK, "No, closed ones", DAILY_TASK.replace("open", "closed")),
        (DAILY_TASK, "Look for closed ones instead", DAILY_TASK.replace("open", "closed")),
        (CLOSED_TICKETS, "Open tickets only", CLOSED_TICKETS.replace("closed", "open")),
        (DAILY_TASK, "Open tickets only", DAILY_TASK.replace("open bugs", "open tickets")),
        (MONDAY_TASK, "Only tasks", MONDAY_TASK.replace("bugs", "tasks")),
        (MONDAY_TASK, "Closed ones", MONDAY_TASK.replace("new bugs", "new closed bugs")),
        (
            DAILY_TASK,
            "Not updated for 10 days",
            DAILY_TASK.replace("open bugs", "open bugs not updated for 10 days"),
        ),
        (
            DAILY_TASK,
            "With no update for two weeks",
            DAILY_TASK.replace("open bugs", "open bugs with no update for two weeks"),
        ),
        (
            DAILY_TASK,
            "No updates in 10 days",
            DAILY_TASK.replace("open bugs", "open bugs with no updates in 10 days"),
        ),
        (NOT_UPDATED, "Not updated for 10 days", NOT_UPDATED.replace("5 days", "10 days")),
        (
            NOT_UPDATED,
            "Closed ones, not updated for 10 days",
            NOT_UPDATED.replace("open", "closed").replace("5 days", "10 days"),
        ),
        (
            "Bugs in KAN, every Monday at 9am, in one new ticket in KAN.",
            "Closed ones",
            "Closed bugs in KAN, every Monday at 9am, in one new ticket in KAN.",
        ),
        (
            DAILY_TASK,
            "Make it 10 am. Only bugs and tasks",
            "Every day at 10 am, list the open bugs and tasks in KAN in one new ticket in KAN.",
        ),
    ],
)
def test_a_follow_up_changes_what_the_search_looks_for_in_its_own_words(
    before: str, now: str, whole: str
) -> None:
    """The kinds of ticket, open or done, and how long since an update replace the task before's
    own phrase for them. Everything else stays as it was."""
    assert composed(before, now) == whole


@pytest.mark.parametrize(
    ("before", "now", "whole"),
    [
        (
            DAILY_TASK,
            "Put the ticket in OPS",
            "Every day at 8am, list the open bugs in KAN in one new ticket in OPS.",
        ),
        (
            MONDAY_TASK,
            "Put the ticket in OPS instead",
            "Every Monday at 9am, list last week's new bugs in KAN in one ticket in OPS.",
        ),
        (TWO_PLACES, "Raise it in MOCK", TWO_PLACES.replace("OPS", "MOCK")),
        (
            "Every Monday at 9am, list the open bugs in KAN in one SVC ticket.",
            "The ticket goes in OPS",
            "Every Monday at 9am, list the open bugs in KAN in one OPS ticket.",
        ),
        (KAN_TASK, "Put it in OPS", KAN_TASK.replace("KAN", "OPS")),
        (
            DAILY_TASK,
            "Only bugs and tasks. Put the ticket in OPS",
            "Every day at 8am, list the open bugs and tasks in KAN in one new ticket in OPS.",
        ),
    ],
)
def test_a_follow_up_moves_only_the_new_ticket_to_another_project(
    before: str, now: str, whole: str
) -> None:
    """Where the result goes changes the project of the new ticket. The project the search looks
    in stays as it was."""
    assert composed(before, now) == whole


@pytest.mark.parametrize(
    ("before", "now"),
    [
        # The task before searches nothing, so there is no phrase to replace.
        (KAN_TASK, "Only bugs"),
        (KAN_TASK, "Closed ones"),
        # It says open in two places, so changing one would leave the other at odds.
        ("List the open bugs in KAN that are still open in one ticket.", "Closed ones"),
        # It names an update in words code can't replace.
        (
            "Every day, list the bugs updated this week in KAN in one ticket.",
            "Not updated for 10 days",
        ),
        # Two searches: code can't tell which one changes.
        (
            "Every day, list the open bugs and the closed tasks in KAN in one ticket.",
            "Only stories",
        ),
        # The task before makes no ticket, or two.
        ("Every Monday at 9am, list the open bugs in KAN.", "Put the ticket in OPS"),
        (
            "Every Monday at 9am, list last week's new tickets in KAN in one ticket.",
            "Put the ticket in OPS",
        ),
        # A project apart from the ticket and another besides: which one holds the ticket?
        ("In OPS, create one ticket that lists the open bugs in KAN.", "Put the ticket in MOCK"),
        # Nothing to change, two values for one part, or no number of days.
        (DAILY_TASK, "Tickets"),
        (DAILY_TASK, "Closed ones. Open ones."),
        (DAILY_TASK, "Not updated for a while"),
        (DAILY_TASK, "open bugs in KAN"),
        (DAILY_TASK, "Only bugs in OPS"),
        (DAILY_TASK, "Put the ticket in ops"),
        # Words that add to the search: replacing its phrase can't say that.
        (DAILY_TASK, "and the closed ones too"),
        (DAILY_TASK, "Tasks as well"),
        (DAILY_TASK, "Also stories"),
    ],
)
def test_a_search_or_a_place_code_cant_find_in_the_task_before_is_not_composed(
    before: str, now: str
) -> None:
    """Code never guesses where a new value goes, so the follow-up gets today's answer."""
    assert composed(before, now) is None


def test_the_changed_fields_are_named() -> None:
    request = AnswerRequest(
        task="Only bugs and tasks. Put the ticket in OPS",
        model=answer_request().model,
        previous=PreviousTurn(request=DAILY_TASK, kind="setup_card"),
    )
    with task_state(True):
        found = composed_request(request)
    assert found is not None and found.changed == ("destination", "look_for")


def test_a_composed_request_is_never_longer_than_a_typed_one() -> None:
    long_task = f"{DAILY_TASK} Note: {'x' * (COMPOSED_LIMIT - len(DAILY_TASK) - 10)}"
    assert composed(long_task, "Call it Bug list") is None
