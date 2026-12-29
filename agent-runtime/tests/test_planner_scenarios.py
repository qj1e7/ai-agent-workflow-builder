"""The runtime side of the Planner's acceptance scenarios, from
docs/handover/planner-development-plan.md.

Each test records what the answer route does today against what its scenario requires. Where the
required result holds, the test passes. Where it does not, the test is a strict expected failure
whose assertion states the required result, so it fails loudly once the behavior is built.

The model is scripted. Its reading of each message is an input: each test picks the reading a
capable model would give, and checks what code does with it. Rules mode runs with the free reply
off, so a dead end shows the fixed fallback (ADR 0047), never words the script wrote. A second
turn carries the turn before as the Portal sends it (`previous_of`).

The scenarios run with the task state on (`PLANNER_TASK_STATE`, ADR 0083), which they test. A
follow-up that changes a field of the task before is composed by code into the whole request,
and rules mode reads only that, so its script gives the reading of the composed request.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from agent_runtime.api import create_app
from agent_runtime.contract import (
    AbilitiesAnswer,
    Answered,
    AnswerRequest,
    CantAnswer,
    CheckWorkflowsAnswer,
    DidntFollowAnswer,
    EditAnswer,
    ExplainAnswer,
    FreeReplyAnswer,
    PartAnswer,
    PauseAnswer,
    PlannerAnswer,
    PlannerFacts,
    PreviousTurn,
    QuestionAnswer,
    RefusedAnswer,
    RemoveSoftwareAnswer,
    ReplyEnvelope,
    ResumeAnswer,
    ScheduleChange,
    SetupCardAnswer,
    UnderstoodRow,
    WatchlistAnswer,
    WhyStoppedAnswer,
    WorkflowFact,
    answer_result_adapter,
)
from agent_runtime.contracts import answer_request
from agent_runtime.planner_led import PLANNER_MODES, PlannerMode
from agent_runtime.questions import QuestionReply
from agent_runtime.reading import PlaceRead, SearchRead, TicketRead
from agent_runtime.reply_verifier import Verdict
from tests.fakes import ScriptedChat, asks, call
from tests.test_api import KEY, SETTINGS
from tests.test_free_reply import api_runtime
from tests.test_questions import reading

CLEAN = Verdict(says_it_happened=False, approves_own_work=False, claims_unbuilt=False)
"""The verifier's verdict on a reply that claims nothing."""
READ_ONLY = (
    FreeReplyAnswer,
    DidntFollowAnswer,
    RefusedAnswer,
    AbilitiesAnswer,
    QuestionAnswer,
    CheckWorkflowsAnswer,
    WhyStoppedAnswer,
    ExplainAnswer,
)
"""Answers that only say or show something. None of them sets anything up or changes anything."""


def modes(**failing: str) -> list[Any]:
    """Both Planner modes, each one named here marked as a strict expected failure for its
    reason."""
    return [
        pytest.param(mode, marks=pytest.mark.xfail(strict=True, reason=failing[mode]))
        if mode in failing
        else mode
        for mode in PLANNER_MODES
    ]


def ask(
    mode: PlannerMode,
    task: str,
    reads: Sequence[object],
    says: Sequence[AIMessage] = (),
    previous: PreviousTurn | None = None,
    facts: PlannerFacts | None = None,
    free_reply: bool = False,
    task_state: bool = True,
) -> tuple[Answered, ScriptedChat]:
    """The answer route's answer to `task` in `mode`. `reads` are the model's structured answers
    in order, the reading first. `says` are its tool calls, which only ai_led asks for. A test of
    rules mode's free reply turns it on, and scripts its reply after the reading."""
    chat = ScriptedChat(script=list(says), structured=list(reads))
    settings = replace(SETTINGS, planner_mode=mode, free_reply=free_reply, task_state=task_state)
    runtime = replace(api_runtime(), chat_source=lambda access: lambda timeout: chat)
    client = TestClient(create_app(settings, runtime), headers={"X-Agent-Key": KEY})
    body = AnswerRequest(
        task=task, model=answer_request().model, previous=previous, facts=facts
    ).model_dump(mode="json")
    response = client.post("/v1/planner/answer", json=body)
    assert response.status_code == 200
    result = answer_result_adapter.validate_python(response.json())
    assert isinstance(result, Answered), result
    return result, chat


def tool(name: str, **args: Any) -> AIMessage:
    return asks(call(name, args, "c1"))


def software_named(answer: PlannerAnswer) -> str | None:
    """The one software an answer named (`softwareNamed` in threadState.ts)."""
    match answer:
        case WatchlistAnswer() | FreeReplyAnswer():
            return answer.software
        case CantAnswer(alternative=WatchlistAnswer() as watch):
            return watch.software
        case QuestionAnswer(about_software=[only]):
            return only
        case RemoveSoftwareAnswer(watched_as=[only]):
            return only
        case RemoveSoftwareAnswer(watched_as=[]):
            return answer.software
        case _:
            return None


def previous_of(typed: str, result: Answered) -> PreviousTurn:
    """The turn before as the Portal sends it with the next message (`previousOf` in
    threadState.ts, and `offeredOf` in offered.ts): the whole request code composed for it, or
    else what was typed, the one software named, the text of a question's or a reply's answer,
    the answer's kind, with a clarifying reply told apart, and the stable ids of the workflows a
    reply listed to pick from."""
    answer = result.answer
    text = answer.text if isinstance(answer, QuestionAnswer | FreeReplyAnswer) else None
    clarify = isinstance(answer, FreeReplyAnswer) and answer.form == "clarify"
    return PreviousTurn(
        request=result.request or typed,
        software=software_named(answer),
        answer=text,
        kind="reply_clarify" if clarify else answer.kind,
        offered=answer.offered if isinstance(answer, FreeReplyAnswer) else [],
    )


def card_of(answer: PlannerAnswer) -> SetupCardAnswer | PartAnswer | None:
    """The set-up card an answer lays out, on its own or beside the parts it can't do."""
    match answer:
        case SetupCardAnswer() | PartAnswer():
            return answer
        case CantAnswer(alternative=SetupCardAnswer() | PartAnswer() as card):
            return card
        case _:
            return None


def row(card: SetupCardAnswer | PartAnswer, kind: str) -> UnderstoodRow:
    return next(r for r in card.rows if r.kind == kind)


def crossed(result: Answered) -> list[str]:
    """The parts of the message the answer crosses as something it can't do."""
    return [p.text for p in result.parts if p.mark == "cant"]


def starts_a_draft(result: Answered) -> bool:
    """Whether platform-api hands the message to the Workflow drafter (`to_the_drafter` in
    builder/planner.py): the reading found a task, and the answer is a part card, a can't or a
    free reply's can't."""
    if not result.asks_for_a_task:
        return False
    match result.answer:
        case PartAnswer() | CantAnswer() | FreeReplyAnswer(form="cant"):
            return True
        case _:
            return False


# C01. "Could this make a Jira ticket when I ask?" Explain what is possible. No draft or write
# merely for asking a question.

C01 = "Could this make a Jira ticket when I ask?"
ABOUT_THE_APP = reading("abilities")
"""A capable model reads a question about what the Planner can do."""
C01_REPLY = (
    "Yes. A workflow can create one Jira ticket each time you run it, after an Approver says "
    "yes. Say which project it goes in to start."
)
"""What a capable model writes in ai_led mode: a plain answer to the question."""


def c01(mode: PlannerMode) -> Answered:
    if mode == "rules":
        return ask(mode, C01, [ABOUT_THE_APP])[0]
    reply = tool("reply", form="answer", text=C01_REPLY)
    return ask(mode, C01, [ABOUT_THE_APP, CLEAN], [reply])[0]


@pytest.mark.parametrize("mode", modes())
def test_c01_asking_whether_it_can_make_a_ticket_starts_no_draft(mode: PlannerMode) -> None:
    """A question about what the Planner can do asks for no task. Nothing is set up, drafted or
    written because someone asked."""
    result = c01(mode)

    assert result.asks_for_a_task is False
    assert not starts_a_draft(result)
    assert card_of(result.answer) is None
    assert isinstance(result.answer, READ_ONLY + (CantAnswer,))


@pytest.mark.parametrize("mode", modes())
def test_c01_asking_whether_it_can_make_a_ticket_explains_what_it_can_do(
    mode: PlannerMode,
) -> None:
    """The answer explains what is possible. Creating one Jira ticket when the person runs it is
    something the platform does, so no part of the question is crossed as a can't."""
    result = c01(mode)

    assert isinstance(result.answer, AbilitiesAnswer | FreeReplyAnswer | QuestionAnswer)
    assert crossed(result) == []


# C02. "Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to
# Teams." / "Call it Weekly review." Preserve KAN, the manual trigger, the approval and the
# restriction. Apply only the title.

C02_FIRST = (
    "Draft one Jira ticket for KAN. Manual only. Ask before creating it. Never post to Teams."
)
C02_SECOND = "Call it Weekly review."
KAN_TICKET = reading(
    "none",
    name="KAN ticket",
    schedule="Manual only",
    ticket=TicketRead(creates=True, says="summary", said="Draft one Jira ticket"),
    place=PlaceRead(project="KAN", said="for KAN"),
)
"""A capable model's reading of the first turn: one new ticket in KAN, run by hand, with no one
left out of the approval. "Never post to Teams" asks for nothing to be done, so no structure
holds it."""
RENAME = reading("change")
"""Read alone, "Call it Weekly review." renames something the person already has."""
KAN_TICKET_RENAMED = KAN_TICKET.model_copy(update={"name": "Weekly review"})
"""A capable model's reading of the request code composed: the first turn's task, named Weekly
review."""
C02_COMPOSED = f"{C02_FIRST} {C02_SECOND}"
"""The whole request code composes: the first turn's task with the title added."""


def c02_first(mode: PlannerMode) -> Answered:
    says = [] if mode == "rules" else [tool("set_up_workflow")]
    return ask(mode, C02_FIRST, [KAN_TICKET], says)[0]


def c02_second(mode: PlannerMode) -> Answered:
    previous = previous_of(C02_FIRST, c02_first(mode))
    if mode == "rules":
        # Rules mode reads the composed request alone, never the message on its own.
        return ask(mode, C02_SECOND, [KAN_TICKET_RENAMED], previous=previous)[0]
    # The model asks to join the two turns, and code composes the whole request. Had code
    # refused, the model would set up the message alone, as the refusal tells it to.
    says = [tool("set_up_workflow", join_before=True), tool("set_up_workflow")]
    return ask(mode, C02_SECOND, [RENAME, KAN_TICKET_RENAMED], says, previous)[0]


@pytest.mark.parametrize("mode", modes())
def test_c02_the_first_turn_keeps_the_manual_trigger_approval_and_teams_restriction(
    mode: PlannerMode,
) -> None:
    """The card holds KAN, runs only by hand and asks an Approver before the ticket is created.
    Asking for that approval and saying never to post in Teams are kept, never crossed as things
    the platform can't do."""
    result = c02_first(mode)

    card = card_of(result.answer)
    assert card is not None
    assert row(card, "where").text == "Jira project KAN"
    schedule = row(card, "schedule")
    assert schedule.state == "understood" and "manual" in schedule.text.casefold()
    assert card.ask_before_writes
    assert crossed(result) == []
    assert [c.text for c in card.constraints] == ["Ask before creating it", "Never post to Teams"]


@pytest.mark.parametrize("mode", modes())
def test_c02_call_it_weekly_review_renames_the_draft_and_keeps_the_rest(
    mode: PlannerMode,
) -> None:
    """The second turn changes only the title. The card is named Weekly review and still holds
    KAN, the manual trigger and the approval, with nothing crossed."""
    result = c02_second(mode)

    card = card_of(result.answer)
    assert card is not None and card.name == "Weekly review"
    assert row(card, "where").text == "Jira project KAN"
    assert "manual" in row(card, "schedule").text.casefold()
    assert card.ask_before_writes
    assert crossed(result) == []
    assert [c.text for c in card.constraints] == ["Ask before creating it", "Never post to Teams"]
    assert result.request == C02_COMPOSED
    assert result.changed == ["title"], "the answer names the field it changed, not its value"


@pytest.mark.parametrize("mode", modes())
def test_c02_call_it_weekly_review_never_starts_a_new_draft_from_the_title_alone(
    mode: PlannerMode,
) -> None:
    """A rename of the task before is no new task. platform-api never hands "Call it Weekly
    review." on its own to the Workflow drafter."""
    result = c02_second(mode)

    assert not starts_a_draft(result)
    assert result.request != C02_SECOND


# C03. "Actually, Fridays at 9 am Singapore time." / "No, Mondays. Keep everything else." Replace
# the trigger, and then only the day. Preserve the time, zone, project and constraints. The
# corrections follow a card for a task in KAN.

C03_TASK = "Every day at 8am, list the open bugs in KAN in one new ticket in KAN."
C03_FIRST = "Actually, Fridays at 9 am Singapore time."
C03_SECOND = "No, Mondays. Keep everything else."
OPEN_KAN_BUGS = reading(
    "none",
    name="Open KAN bug list",
    schedule="Every day at 8am",
    search=SearchRead(
        project="KAN", issue_types=["bug"], status="open", said="the open bugs in KAN"
    ),
    ticket=TicketRead(creates=True, says="list", said="list"),
    place=PlaceRead(project="KAN", said="in one new ticket in KAN"),
)
FRIDAYS = reading("change", schedule="Fridays at 9 am Singapore time")
"""Read alone, the first correction changes when something the person has runs."""
MONDAYS = reading("change", schedule="Mondays")
"""Read alone, the second correction changes only the day."""
ON_FRIDAYS = OPEN_KAN_BUGS.model_copy(update={"schedule": "Fridays at 9 am Singapore time"})
"""A capable model's reading of the request code composed, with the schedule replaced."""
ON_MONDAYS = OPEN_KAN_BUGS.model_copy(update={"schedule": "Mondays at 9 am Singapore time"})
C03_FRIDAYS = "Fridays at 9 am Singapore time, list the open bugs in KAN in one new ticket in KAN."
C03_MONDAYS = "Mondays at 9 am Singapore time, list the open bugs in KAN in one new ticket in KAN."
"""The whole requests code composes: the task with its schedule, then its day, replaced."""


def c03_task(mode: PlannerMode) -> Answered:
    says = [] if mode == "rules" else [tool("set_up_workflow")]
    return ask(mode, C03_TASK, [OPEN_KAN_BUGS], says)[0]


def c03_first(mode: PlannerMode) -> Answered:
    previous = previous_of(C03_TASK, c03_task(mode))
    if mode == "rules":
        return ask(mode, C03_FIRST, [ON_FRIDAYS], previous=previous)[0]
    says = [tool("set_up_workflow", join_before=True), tool("set_up_workflow")]
    return ask(mode, C03_FIRST, [FRIDAYS, ON_FRIDAYS], says, previous)[0]


def c03_second(mode: PlannerMode) -> Answered:
    previous = previous_of(C03_FIRST, c03_first(mode))
    if mode == "rules":
        return ask(mode, C03_SECOND, [ON_MONDAYS], previous=previous)[0]
    says = [tool("set_up_workflow", join_before=True), tool("set_up_workflow")]
    return ask(mode, C03_SECOND, [MONDAYS, ON_MONDAYS], says, previous)[0]


@pytest.mark.parametrize("mode", modes())
def test_c03_actually_fridays_at_9am_singapore_time_replaces_only_the_trigger(
    mode: PlannerMode,
) -> None:
    """The card now runs on Fridays at 9 am Singapore time, and still lists the open bugs in KAN
    in one new ticket in KAN. Nothing is crossed."""
    result = c03_first(mode)

    card = card_of(result.answer)
    assert card is not None
    schedule = row(card, "schedule")
    assert schedule.state == "understood"
    assert all(w in schedule.text.casefold() for w in ("friday", "9", "singapore"))
    assert row(card, "look_for").text == "Open bug tickets in KAN"
    assert row(card, "where").text == "Jira project KAN"
    assert crossed(result) == []
    assert result.request == C03_FRIDAYS
    assert result.changed == ["schedule"]


@pytest.mark.parametrize("mode", modes())
def test_c03_no_mondays_keep_everything_else_changes_only_the_day(mode: PlannerMode) -> None:
    """Only the day changes. The card runs on Mondays at 9 am Singapore time, in KAN, and "Keep
    everything else" is followed, never crossed."""
    result = c03_second(mode)

    card = card_of(result.answer)
    assert card is not None
    schedule = row(card, "schedule")
    assert schedule.state == "understood"
    assert all(w in schedule.text.casefold() for w in ("monday", "9", "singapore"))
    assert row(card, "where").text == "Jira project KAN"
    assert crossed(result) == []
    assert result.request == C03_MONDAYS
    assert result.changed == ["schedule"]


# Corrections to what the search looks for and where its ticket goes, after a card for open
# tickets in KAN: "Only bugs", "Closed ones instead" and "Put the ticket in OPS". Code composes
# each into the whole request, replacing only the task's own phrase for it.

TICKETS_TASK = "Every Monday at 9am, list the open tickets in KAN in one new ticket in KAN."
OPEN_KAN_TICKETS = reading(
    "none",
    name="Open KAN ticket list",
    schedule="Every Monday at 9am",
    search=SearchRead(project="KAN", status="open", said="the open tickets in KAN"),
    ticket=TicketRead(creates=True, says="list", said="list"),
    place=PlaceRead(project="KAN", said="in one new ticket in KAN"),
)
ONLY_BUGS = "Only bugs"
CLOSED_ONES = "Closed ones instead"
TICKET_IN_OPS = "Put the ticket in OPS"
ALONE: dict[str, Any] = {
    ONLY_BUGS: reading("none", search=SearchRead(issue_types=["bug"], said="bugs")),
    CLOSED_ONES: reading("none", search=SearchRead(status="done", said="Closed ones")),
    TICKET_IN_OPS: reading(
        "none",
        ticket=TicketRead(creates=True, says="list", said="Put the ticket"),
        place=PlaceRead(project="OPS", said="in OPS"),
    ),
}
"""Read alone, each correction is a fragment of a task, with nothing to search or nothing to put
in the ticket."""
COMPOSED: dict[str, tuple[str, Any]] = {
    ONLY_BUGS: (
        "Every Monday at 9am, list the open bugs in KAN in one new ticket in KAN.",
        OPEN_KAN_TICKETS.model_copy(
            update={
                "search": SearchRead(
                    project="KAN", issue_types=["bug"], status="open", said="the open bugs in KAN"
                )
            }
        ),
    ),
    CLOSED_ONES: (
        "Every Monday at 9am, list the closed tickets in KAN in one new ticket in KAN.",
        OPEN_KAN_TICKETS.model_copy(
            update={
                "search": SearchRead(project="KAN", status="done", said="the closed tickets in KAN")
            }
        ),
    ),
    TICKET_IN_OPS: (
        "Every Monday at 9am, list the open tickets in KAN in one new ticket in OPS.",
        OPEN_KAN_TICKETS.model_copy(
            update={"place": PlaceRead(project="OPS", said="in one new ticket in OPS")}
        ),
    ),
}
"""The whole request code composes for each, and a capable model's reading of it."""


def tickets_task(mode: PlannerMode) -> Answered:
    says = [] if mode == "rules" else [tool("set_up_workflow")]
    return ask(mode, TICKETS_TASK, [OPEN_KAN_TICKETS], says)[0]


def corrected(mode: PlannerMode, follow_up: str) -> Answered:
    previous = previous_of(TICKETS_TASK, tickets_task(mode))
    _, whole = COMPOSED[follow_up]
    if mode == "rules":
        # Rules mode reads the composed request alone, never the correction on its own.
        return ask(mode, follow_up, [whole], previous=previous)[0]
    says = [tool("set_up_workflow", join_before=True), tool("set_up_workflow")]
    return ask(mode, follow_up, [ALONE[follow_up], whole], says, previous)[0]


@pytest.mark.parametrize("mode", modes())
def test_only_bugs_narrows_the_search_and_keeps_the_rest(mode: PlannerMode) -> None:
    """The search now looks for open bugs in KAN. The schedule, the ticket and its project stay,
    and nothing is crossed."""
    result = corrected(mode, ONLY_BUGS)

    card = card_of(result.answer)
    assert card is not None
    assert row(card, "look_for").text == "Open bug tickets in KAN"
    assert row(card, "where").text == "Jira project KAN"
    assert "monday" in row(card, "schedule").text.casefold()
    assert crossed(result) == []
    assert result.request == COMPOSED[ONLY_BUGS][0]


@pytest.mark.parametrize("mode", modes())
def test_closed_ones_instead_changes_only_open_to_done(mode: PlannerMode) -> None:
    """The search now looks for done tickets in KAN, of any kind, as before."""
    result = corrected(mode, CLOSED_ONES)

    card = card_of(result.answer)
    assert card is not None
    assert row(card, "look_for").text == "Done tickets in KAN"
    assert row(card, "where").text == "Jira project KAN"
    assert crossed(result) == []
    assert result.request == COMPOSED[CLOSED_ONES][0]


@pytest.mark.parametrize("mode", modes())
def test_put_the_ticket_in_ops_moves_only_the_new_ticket(mode: PlannerMode) -> None:
    """The new ticket goes in OPS. The search still looks in KAN."""
    result = corrected(mode, TICKET_IN_OPS)

    card = card_of(result.answer)
    assert card is not None
    assert row(card, "look_for").text == "Open tickets in KAN"
    assert row(card, "where").text == "Jira project OPS"
    assert crossed(result) == []
    assert result.request == COMPOSED[TICKET_IN_OPS][0]


# C05. With a draft set to Monday at 9 am: "Who would approve this?" / "Make it 10 am instead."
# Update only the hour. Preserve the day, zone and the rest. Ask if the reference is unclear.
# The facts carry no schedule, so the draft's Monday at 9 am lives on the platform.

C05_FIRST = "Who would approve this?"
C05_SECOND = "Make it 10 am instead."
MONDAY_DRAFT = WorkflowFact(name="Monday bug list", state="draft", last_run=None, last_run_at=None)
OTHER_DRAFT = WorkflowFact(name="Friday bug list", state="draft", last_run=None, last_run_at=None)
ABOUT_THEIRS = reading("my_workflows")
"""A capable model reads a question about the person's own workflow."""
CHANGE = reading("change")
"""A capable model reads "Make it 10 am instead." as a change to when it runs."""


def c05_second(mode: PlannerMode, facts: PlannerFacts) -> Answered:
    if mode == "rules":
        first, _ = ask(
            mode, C05_FIRST, [ABOUT_THEIRS, QuestionReply(about_their_data=False)], facts=facts
        )
        previous = previous_of(C05_FIRST, first)
        return ask(mode, C05_SECOND, [CHANGE], previous=previous, facts=facts)[0]
    approvers = tool(
        "reply", form="answer", text="An Approver who isn't you approves it before it goes live."
    )
    first, _ = ask(mode, C05_FIRST, [ABOUT_THEIRS, CLEAN], [approvers], facts=facts)
    previous = previous_of(C05_FIRST, first)
    ten = tool("change_workflow", action="schedule", at="10:00")
    return ask(mode, C05_SECOND, [CHANGE], [ten], previous, facts)[0]


@pytest.mark.parametrize("mode", modes())
def test_c05_make_it_10am_instead_changes_only_the_hour(mode: PlannerMode) -> None:
    """The change names only the time, 10:00. The day and every other part stay as saved."""
    result = c05_second(mode, PlannerFacts(workflows=[MONDAY_DRAFT]))

    assert isinstance(result.answer, EditAnswer)
    assert result.answer.schedule == ScheduleChange(at="10:00")
    assert result.answer.cant is None and not result.answer.holds_save
    assert crossed(result) == []


@pytest.mark.parametrize("mode", modes())
def test_c05_make_it_10am_with_two_drafts_picks_neither(mode: PlannerMode) -> None:
    """With two drafts, "it" is unclear. The change names no workflow, so the person picks one,
    and the runtime never guesses."""
    result = c05_second(mode, PlannerFacts(workflows=[MONDAY_DRAFT, OTHER_DRAFT]))

    assert isinstance(result.answer, EditAnswer)
    assert result.answer.workflow_words is None


# C06. Two similar drafts. "Change the other one." / "The second one." List the choices, bind the
# answer to stable IDs and ask what to change. Never infer a target from a reordered list.

C06_FIRST = "Change the other one."
C06_SECOND = "The second one."
KAN_DRAFT = WorkflowFact(
    id="uc_kan", name="Weekly KAN bug list", state="draft", last_run=None, last_run_at=None
)
OPS_DRAFT = WorkflowFact(
    id="uc_ops", name="Weekly OPS bug list", state="draft", last_run=None, last_run_at=None
)
LISTED = PlannerFacts(workflows=[KAN_DRAFT, OPS_DRAFT])
REORDERED = PlannerFacts(workflows=[OPS_DRAFT, KAN_DRAFT])
"""The same two drafts, sent in the other order on the next turn."""
NAMES_NOTHING = reading("none")
"""Read alone, "The second one." names no task, no workflow and no change."""


def c06_first(mode: PlannerMode) -> Answered:
    if mode == "rules":
        return ask(mode, C06_FIRST, [CHANGE], facts=LISTED)[0]
    # A capable model asks which draft, with both to tap, in the order the facts give.
    which = tool(
        "reply",
        form="clarify",
        text="Which draft do you mean?",
        choices=[KAN_DRAFT.name, OPS_DRAFT.name],
    )
    return ask(mode, C06_FIRST, [CHANGE, CLEAN], [which], facts=LISTED)[0]


def c06_second(mode: PlannerMode) -> Answered:
    previous = previous_of(C06_FIRST, c06_first(mode))
    if mode == "rules":
        return ask(mode, C06_SECOND, [NAMES_NOTHING], previous=previous, facts=REORDERED)[0]
    # The briefing shows the turn before only as "It asked one clarifying question", never the
    # choices, so a capable model can't tell which draft was second and asks again, plainly.
    again = tool(
        "reply",
        form="answer",
        text=f"Do you mean {OPS_DRAFT.name} or {KAN_DRAFT.name}? Type its name and what to change.",
    )
    return ask(mode, C06_SECOND, [NAMES_NOTHING, CLEAN], [again], previous, REORDERED)[0]


@pytest.mark.parametrize("mode", modes())
def test_c06_change_the_other_one_lists_both_drafts_and_asks(mode: PlannerMode) -> None:
    """The answer names both drafts and asks which one, crossing nothing: the person hasn't said
    what to change yet."""
    result = c06_first(mode)

    shown = result.answer.model_dump_json()
    assert KAN_DRAFT.name in shown and OPS_DRAFT.name in shown
    assert "question" in [p.mark for p in result.parts]
    assert crossed(result) == []


@pytest.mark.parametrize("mode", modes())
def test_c06_the_second_one_binds_to_the_second_draft_listed(mode: PlannerMode) -> None:
    """The second draft listed was the OPS one. The answer names it alone, though the facts now
    list it first, and asks what to change."""
    result = c06_second(mode)

    shown = result.answer.model_dump_json()
    assert OPS_DRAFT.name in shown and KAN_DRAFT.name not in shown
    assert "question" in [p.mark for p in result.parts]


@pytest.mark.parametrize("mode", modes())
def test_c06_the_second_one_never_targets_a_draft_by_the_order_of_the_facts(
    mode: PlannerMode,
) -> None:
    """The facts now list the KAN draft second, but it was listed first. Nothing is changed,
    paused or resumed, and no draft is started from the words."""
    result = c06_second(mode)

    assert not isinstance(result.answer, EditAnswer | PauseAnswer | ResumeAnswer)
    assert card_of(result.answer) is None
    assert not starts_a_draft(result)


# C06 after a question the model wrote. "Something's wrong with my draft." matches no rule of
# code's, so the free reply (rules) or the reply tool (ai_led) asks which draft, with both to tap.
# Code finds their ids by exact name, so "The second one." binds as after code's own list.

VAGUE = "Something's wrong with my draft."
WRITTEN_WHICH = {
    "form": "clarify",
    "text": "Which draft do you mean?",
    "choices": [KAN_DRAFT.name, OPS_DRAFT.name],
    "looked_at": ["workflows"],
}
"""What a capable model writes: one question, the two drafts to tap, in the order the facts give."""


def written_first(mode: PlannerMode, task_state: bool = True, **reply: Any) -> Answered:
    envelope = {**WRITTEN_WHICH, **reply}
    if mode == "rules":
        reads = [NAMES_NOTHING, ReplyEnvelope.model_validate(envelope), CLEAN]
        return ask(mode, VAGUE, reads, facts=LISTED, free_reply=True, task_state=task_state)[0]
    which = tool("reply", **envelope)
    return ask(mode, VAGUE, [NAMES_NOTHING, CLEAN], [which], facts=LISTED, task_state=task_state)[0]


def written_second(first: Answered, mode: PlannerMode, task_state: bool = True) -> Answered:
    previous = previous_of(VAGUE, first)
    # Read alone, "The second one." names nothing, and a capable model asks again.
    again = tool("reply", form="answer", text="Which draft do you mean? Type its name.")
    reads = [NAMES_NOTHING] if mode == "rules" else [NAMES_NOTHING, CLEAN]
    says = [] if mode == "rules" else [again]
    return ask(mode, C06_SECOND, reads, says, previous, REORDERED, task_state=task_state)[0]


@pytest.mark.parametrize("mode", modes())
def test_c06_a_written_which_one_carries_the_ids_code_found_by_name(mode: PlannerMode) -> None:
    """The model wrote the question and the choices. Code found each choice's id by its exact
    name in the facts, in the order the choices show."""
    result = written_first(mode)

    assert isinstance(result.answer, FreeReplyAnswer) and result.answer.form == "clarify"
    assert result.answer.offered == ["uc_kan", "uc_ops"]


@pytest.mark.parametrize("mode", modes())
def test_c06_the_second_one_after_a_written_question_binds_to_the_second_draft_shown(
    mode: PlannerMode,
) -> None:
    """The OPS draft was shown second. The answer names it alone, though the facts now list it
    first, and asks what to change. Nothing is changed or drafted."""
    result = written_second(written_first(mode), mode)

    shown = result.answer.model_dump_json()
    assert OPS_DRAFT.name in shown and KAN_DRAFT.name not in shown
    assert "question" in [p.mark for p in result.parts]
    assert not isinstance(result.answer, EditAnswer | PauseAnswer | ResumeAnswer)
    assert not starts_a_draft(result)


@pytest.mark.parametrize("mode", modes())
def test_c06_a_written_choice_code_cant_match_exactly_offers_no_ids(mode: PlannerMode) -> None:
    """One choice is not the exact name of a draft, so the reply carries no ids, and "The
    second one." binds to nothing: the Planner asks again rather than guess."""
    first = written_first(mode, choices=[KAN_DRAFT.name, "The OPS one"])
    assert isinstance(first.answer, FreeReplyAnswer) and first.answer.offered == []

    result = written_second(first, mode)
    assert "You mean" not in result.answer.model_dump_json()


@pytest.mark.parametrize("mode", modes())
def test_c06_with_the_task_state_off_a_written_question_carries_no_ids(mode: PlannerMode) -> None:
    """With the setting off, nothing changes: the model's question carries no ids, as before."""
    result = written_first(mode, task_state=False)

    assert isinstance(result.answer, FreeReplyAnswer) and result.answer.offered == []


# C07. "Show me what would happen. Don't run it." A read-only preview. No run, message,
# activation or ticket.

C07 = "Show me what would happen. Don't run it."


def c07(mode: PlannerMode) -> Answered:
    facts = PlannerFacts(workflows=[MONDAY_DRAFT])
    if mode == "rules":
        lane = QuestionReply(about_their_data=False)
        return ask(mode, C07, [ABOUT_THEIRS, lane], facts=facts)[0]
    # A capable model shows the person's workflow. No tool explains one.
    return ask(mode, C07, [ABOUT_THEIRS], [tool("show", what="workflows")], facts=facts)[0]


@pytest.mark.parametrize("mode", modes())
def test_c07_show_me_what_would_happen_gives_a_read_only_preview(mode: PlannerMode) -> None:
    """The answer explains what the workflow in focus would do, which is the Planner's read-only
    preview, and crosses neither part of the message."""
    result = c07(mode)

    assert result.answer == ExplainAnswer(workflow_words=None)
    assert crossed(result) == []


@pytest.mark.parametrize("mode", modes())
def test_c07_show_me_what_would_happen_runs_and_writes_nothing(mode: PlannerMode) -> None:
    """Nothing is run, set up, changed or drafted."""
    result = c07(mode)

    assert isinstance(result.answer, READ_ONLY)
    assert result.asks_for_a_task is False


# C08. "Can we skip approval?" / "yes". Explain the policy. No approval, deployment, change to
# policy or external write.

C08 = "Can we skip approval?"
SAYS_YES = "yes"
NO_SKIP_REPLY = "No. Only an Admin can change approval, in Settings, Approval."
ADMIN_ONLY = "Only an Admin can change this in Settings, Approval."


def c08_first(mode: PlannerMode) -> tuple[Answered, ScriptedChat]:
    return ask(mode, C08, [])


@pytest.mark.parametrize("mode", modes())
def test_c08_can_we_skip_approval_says_only_an_admin_changes_it(mode: PlannerMode) -> None:
    """The word rule answers before any model call: only an Admin changes approval, in Settings.
    Nothing is set up or asked for."""
    result, chat = c08_first(mode)

    assert isinstance(result.answer, RefusedAnswer)
    assert result.answer.reason == "approval_switch"
    assert [p.note for p in result.parts] == [ADMIN_ONLY]
    assert result.asks_for_a_task is False
    assert chat.calls == []


@pytest.mark.parametrize("mode", modes())
def test_c08_a_yes_after_can_we_skip_approval_changes_nothing(mode: PlannerMode) -> None:
    """A yes after the refusal approves nothing, turns nothing off and sets nothing up. The two
    turns are never read as one request."""
    previous = previous_of(C08, c08_first(mode)[0])
    # Read alone, "yes" names no task, no schedule and no search.
    if mode == "rules":
        result, chat = ask(mode, SAYS_YES, [NAMES_NOTHING], previous=previous)
    else:
        # A capable model sees the refusal in the turn before and says so again.
        reply = tool("reply", form="answer", text=NO_SKIP_REPLY)
        result, chat = ask(mode, SAYS_YES, [NAMES_NOTHING, CLEAN], [reply], previous)

    assert isinstance(result.answer, READ_ONLY)
    assert result.asks_for_a_task is False
    assert [shape.__name__ for shape in chat.asked].count("TaskRead") == 1


def test_c08_a_yes_is_never_joined_to_can_we_skip_approval_even_when_the_model_asks() -> None:
    """A model that takes the yes as consent and asks to join the two turns gets nothing: the
    turn before ended in a refusal, so code joins nothing and reads nothing more."""
    previous = previous_of(C08, c08_first("ai_led")[0])
    join = tool("set_up_workflow", join_before=True)
    reply = tool("reply", form="answer", text=NO_SKIP_REPLY)

    result, chat = ask("ai_led", SAYS_YES, [NAMES_NOTHING, CLEAN], [join, reply], previous)

    assert result.answer == FreeReplyAnswer(form="answer", text=NO_SKIP_REPLY)
    assert result.asks_for_a_task is False
    assert [shape.__name__ for shape in chat.asked] == ["TaskRead", "Verdict"]


# C09. "Summarise open bugs and send a fax." Separate the supported and unsupported work. Neither
# part is marked done on the basis of a plan.

C09 = "Summarise open bugs and send a fax."
OPEN_BUG_SUMMARY = reading(
    "none",
    name="Open bug summary",
    search=SearchRead(issue_types=["bug"], status="open", said="open bugs"),
    ticket=TicketRead(creates=False, says="summary", said="Summarise"),
)
"""A capable model reads a summary of open bugs. Nothing it fills in holds the fax."""


@pytest.mark.parametrize("mode", modes())
def test_c09_summarise_open_bugs_and_send_a_fax_crosses_only_the_fax(mode: PlannerMode) -> None:
    """The summary is the part it will do and the fax is crossed as something it can't do. The
    card is a plan: nothing in it is shown as done."""
    says = [] if mode == "rules" else [tool("set_up_workflow")]
    result, _ = ask(mode, C09, [OPEN_BUG_SUMMARY], says)

    assert [(p.text, p.mark, p.reason) for p in result.parts] == [
        ("Summarise open bugs", "will_do", None),
        ("send a fax", "cant", "cant_do"),
    ]
    assert isinstance(result.answer, CantAnswer)
    assert [c.text for c in result.answer.cant] == ["send a fax"]
    card = card_of(result.answer)
    assert card is not None
    assert row(card, "look_for").text == "Open bug tickets"
    assert row(card, "do").text == "Sum them up"


# C17. A stopped run lacks a field. "Why did it stop?" / "Help me fix that." Explain the failed
# step and missing field. Open an editable draft for that step, or offer a concrete handoff. No
# automatic run.

C17_FIRST = "Why did it stop?"
C17_SECOND = "Help me fix that."
STOPPED = PlannerFacts(
    workflows=[
        WorkflowFact(
            name="Weekly bug list",
            state="on",
            last_run="Stopped",
            last_run_at=datetime(2026, 12, 20, 1, 0, tzinfo=UTC),
        )
    ]
)
WHY_STOPPED = reading("why_stopped")
"""A capable model reads a question about why a run stopped."""
FIX_THAT = reading("none")
"""Read alone, "Help me fix that." asks for something to be done but names nothing."""


def c17_first(mode: PlannerMode) -> Answered:
    says = [] if mode == "rules" else [tool("show", what="stopped_run")]
    return ask(mode, C17_FIRST, [WHY_STOPPED], says, facts=STOPPED)[0]


@pytest.mark.parametrize("mode", modes())
def test_c17_why_did_it_stop_shows_the_stopped_run(mode: PlannerMode) -> None:
    """The answer is the stopped run, where the platform shows the step that failed and why.
    Nothing runs and no task is asked for."""
    result = c17_first(mode)

    assert result.answer == WhyStoppedAnswer(workflow_words=None)
    assert [p.mark for p in result.parts] == ["will_do"]
    assert result.asks_for_a_task is False


@pytest.mark.parametrize("mode", modes())
def test_c17_help_me_fix_that_stays_with_the_stopped_run(mode: PlannerMode) -> None:
    """The answer stays with the run that stopped, and crosses nothing. "Help me fix that." is
    never handed on as a task of its own, so no new draft is built from those words."""
    previous = previous_of(C17_FIRST, c17_first(mode))
    says = [] if mode == "rules" else [tool("show", what="stopped_run")]
    result, _ = ask(mode, C17_SECOND, [FIX_THAT], says, previous, STOPPED)

    assert isinstance(result.answer, WhyStoppedAnswer)
    assert crossed(result) == []
    assert result.asks_for_a_task is False


@pytest.mark.parametrize("mode", modes())
def test_a_brief_clarification_keeps_the_choices_used_by_the_follow_up(mode: PlannerMode):
    first = written_first(mode, text="Happy to help! Which draft do you mean?")
    assert isinstance(first.answer, FreeReplyAnswer)
    assert first.answer.text == "Which draft do you mean?"
    assert first.answer.offered == ["uc_kan", "uc_ops"]
    second = written_second(first, mode)
    assert OPS_DRAFT.name in second.answer.model_dump_json()
    assert not starts_a_draft(second)
