import pytest

from agent_runtime.answers import asks_for_a_task
from agent_runtime.contract import FreeReplyAnswer, PlannerFacts, PreviousTurn, RefusedAnswer
from agent_runtime.contracts import answer_request
from agent_runtime.intent import direct_response
from agent_runtime.planner_led import PlannerMode
from agent_runtime.reading import SkipRead, TaskRead
from agent_runtime.task_state import task_state
from tests.test_conversation import DRAFT, PLAN
from tests.test_planner_scenarios import ask, modes, previous_of

ONE_OFF = "book me a meeting room for friday"


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        ONE_OFF,
        "Please reserve a conference room for Friday at 2 pm.",
        "Can you book meeting rooms?",
        "Any chance of a meeting room on Friday?",
        "I need a room this Friday at 2 pm for six people. Can you book one for me?",
        "I’m looking for a meeting room this coming Friday. Can you help me get one?",
        "I'm looking for a desk for tomorrow.",
        "Could you help me find an available conference room this Friday?",
        "Do you support booking meeting rooms?",
        "Is it possible to book a room for Friday?",
        "Can you reserve conference room 4B for Friday?",
        "BOOK ME A ROOM FOR 3PM!",
    ],
)
def test_one_off_or_capability_gets_a_direct_answer_without_waiting_for_a_model(
    mode: PlannerMode, words: str
):
    result, chat = ask(mode, words, [], free_reply=True)
    assert not chat.calls
    assert not result.asks_for_a_task
    assert isinstance(result.answer, FreeReplyAnswer) and result.answer.form == "cant"
    text = result.answer.text.casefold()
    assert ("desk" if "desk" in words else "room") in text and "booking system" in text
    assert ("friday" in text) == ("friday" in words.casefold())
    assert not any(term in text for term in ("jira", "confluence", "n8n", "i booked"))
    assert not result.answer.offer
    assert result.parts and all(part.mark == "cant" for part in result.parts)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "follow_up",
    [
        "Actually, every Monday",
        "Actually, I want to do this every Monday.",
        "Make that weekly on Monday",
    ],
)
def test_explicit_repeat_changes_the_single_day_and_preserves_details(
    mode: PlannerMode, follow_up: str
):
    first = "Reserve a meeting room for six people on Friday at 2 pm."
    previous, _ = ask(mode, first, [])
    result, chat = ask(mode, follow_up, [], previous=previous_of(first, previous))
    assert not chat.calls
    assert result.asks_for_a_task
    assert result.request is not None
    whole = result.request.lower()
    assert "meeting room" in whole and "six people" in whole and "2 pm" in whole
    assert "monday" in whole and "friday" not in whole
    assert "schedule" in result.changed


@pytest.mark.parametrize("mode", modes())
def test_bare_day_is_a_one_off_correction_not_invented_recurrence(mode: PlannerMode):
    first, _ = ask(mode, ONE_OFF, [])
    result, _ = ask(mode, "Actually, Monday", [], previous=previous_of(ONE_OFF, first))
    assert not result.asks_for_a_task
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Monday" in result.answer.text and "Friday" not in result.answer.text


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "question",
    [
        "Can you do that every week?",
        "Can it do that every week?",
        "Could you book meeting rooms every Monday?",
        "Is it possible to book a room every Friday?",
        "Can you book room A every Thursday?",
        "Could you book room B for 5 people each Tuesday at 2 pm?",
        "Can you reserve meeting room 301 every week?",
        "Can you reserve desk B7 on Mondays?",
    ],
)
def test_exploring_a_recurring_capability_is_not_an_instruction_to_start_a_draft(
    mode: PlannerMode, question: str
):
    first, _ = ask(mode, ONE_OFF, [])
    result, chat = ask(mode, question, [], previous=previous_of(ONE_OFF, first))
    assert not result.asks_for_a_task and not chat.calls
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "booking system" in result.answer.text and "workflow" in result.answer.text
    assert result.request in (None, ONE_OFF) and result.changed == []


@pytest.mark.parametrize("mode", modes())
def test_recurring_question_acknowledges_the_time_and_id_without_asking_for_them_again(
    mode: PlannerMode,
):
    result, chat = ask(mode, "Could you book room B for 5 people each Tuesday at 2 pm?", [])
    assert not result.asks_for_a_task and not chat.calls
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "room B for 5 people each Tuesday at 2 pm" in result.answer.text
    assert "a time" not in result.answer.text and "booking system" in result.answer.text


@pytest.mark.parametrize("mode", modes())
def test_repeating_a_named_room_keeps_the_identifier_and_capacity(mode: PlannerMode):
    task = "Reserve meeting room 3B for six people this Friday at noon."
    first, _ = ask(mode, task, [])
    next_turn, chat = ask(mode, "Actually, every Monday", [], previous=previous_of(task, first))
    assert next_turn.asks_for_a_task and not chat.calls
    assert next_turn.request == "Reserve meeting room 3B for six people every Monday at noon"


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("next_turn", "expected", "field"),
    [
        (
            "Build a manual booking workflow",
            "Build a manual workflow to book a meeting room for Friday at 2 pm",
            "by_hand",
        ),
        ("Actually, every Monday", "Book a meeting room every Monday at 2 pm", "schedule"),
    ],
)
def test_a_capability_question_keeps_the_last_request_for_an_explicit_instruction(
    mode: PlannerMode, next_turn: str, expected: str, field: str
):
    words = "Book a meeting room for Friday at 2 pm"
    first, _ = ask(mode, words, [])
    question = "Can you do that every week?"
    info, _ = ask(mode, question, [], previous=previous_of(words, first))
    assert info.request == words and info.changed == [] and not info.asks_for_a_task
    result, chat = ask(mode, next_turn, [], previous=previous_of(question, info))
    assert not chat.calls
    assert result.asks_for_a_task and result.request == expected
    assert result.changed == [field]


@pytest.mark.parametrize("mode", modes())
def test_approval_refusal_still_wins_over_a_room_request(mode: PlannerMode):
    result, chat = ask(mode, "Book a meeting room every Friday and I'll approve it myself", [])
    assert isinstance(result.answer, RefusedAnswer)
    assert not result.asks_for_a_task and not chat.calls


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "question",
    ["Who approves it?", "Who would sign off?", "Quick question, who signs off on that?"],
)
def test_asking_who_approves_without_a_plan_explains_the_rule_not_a_specific_decision(
    mode: PlannerMode, question: str
):
    result, chat = ask(mode, question, [])
    assert not chat.calls and not result.asks_for_a_task
    assert not result.changed and not result.request
    assert isinstance(result.answer, FreeReplyAnswer) and result.answer.form == "answer"
    assert "Approver" in result.answer.text and "if" in result.answer.text.casefold()
    assert "draft" in result.answer.text and "booking" not in result.answer.text
    assert "approved" not in result.answer.text.casefold()


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("subject", "question", "correction"),
    [
        ("a meeting room for 8 people", "Who approves it?", "Actually Monday at 9:15, not Friday."),
        ("desk B7", "Who would sign off?", "Monday at 9:15 instead of Friday."),
        ("room A", "Who signs off on that?", "Monday at 9:15 rather than Friday"),
    ],
)
def test_a_booking_survives_an_approval_question_and_one_off_day_correction(
    mode: PlannerMode, subject: str, question: str, correction: str
):
    words = f"Book {subject} on Friday at 9 am"
    first, _ = ask(mode, words, [])
    side, chat = ask(mode, question, [], previous=previous_of(words, first))
    assert not chat.calls and not side.asks_for_a_task
    assert side.request == words and not side.changed
    assert isinstance(side.answer, FreeReplyAnswer)
    assert "booking system" in side.answer.text and "approval" in side.answer.text
    assert "workflow" not in side.answer.text and "Approver" not in side.answer.text
    moved, chat = ask(mode, correction, [], previous=previous_of(question, side))
    assert not chat.calls and not moved.asks_for_a_task
    assert moved.request == f"Book {subject} Monday at 9:15" and moved.changed == ["schedule"]
    assert isinstance(moved.answer, FreeReplyAnswer)
    assert moved.answer.form == "answer" and subject in moved.answer.text
    assert "Nothing was booked" in moved.answer.text
    assert "Monday at 9:15" in moved.answer.text and "Friday" not in moved.answer.text
    repeat, chat = ask(
        mode, "Can you do that every week?", [], previous=previous_of(correction, moved)
    )
    assert not chat.calls and not repeat.asks_for_a_task and not repeat.changed
    assert isinstance(repeat.answer, FreeReplyAnswer)
    assert repeat.answer.form == "cant"
    assert subject in repeat.answer.text and "Monday at 9:15" in repeat.answer.text
    assert repeat.request == moved.request


@pytest.mark.parametrize("mode", modes())
def test_replacing_the_wrong_day_preserves_the_one_off_request(mode: PlannerMode):
    words = "Book a room Friday at 9 am"
    first, _ = ask(mode, words, [])
    correction = "Actually Monday at 9:15, not Tuesday"
    mismatch, chat = ask(mode, correction, [], previous=previous_of(words, first))
    assert not chat.calls and not mismatch.asks_for_a_task
    assert mismatch.request == words and not mismatch.changed
    assert isinstance(mismatch.answer, FreeReplyAnswer)
    assert "Friday" in mismatch.answer.text and "?" in mismatch.answer.text
    fixed, _ = ask(mode, "Monday", [], previous=previous_of(correction, mismatch))
    assert fixed.request == "Book a room Monday at 9 am"


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize("clock", ["17pm", "2:91 pm", "28", "24:05", "0 am"])
def test_bad_booking_clocks_ask_for_a_time_and_keep_the_original_request(
    mode: PlannerMode, clock: str
):
    before = PreviousTurn(request=ONE_OFF, kind="reply")
    result, chat = ask(mode, f"Monday at {clock}, not Friday", [], previous=before)
    assert not chat.calls and not result.asks_for_a_task
    assert result.request == ONE_OFF and not result.changed
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "time" in result.answer.text and "?" in result.answer.text
    assert clock not in result.answer.text


@pytest.mark.parametrize("mode", modes())
def test_a_new_day_cannot_carry_an_invalid_hour_into_a_booking_workflow(mode: PlannerMode):
    previous = PreviousTurn(request="Book desk B7 on Friday at 17pm", kind="reply")
    result, chat = ask(mode, "Make it every Monday", [], previous=previous)
    assert not chat.calls and not result.asks_for_a_task
    assert not result.changed and result.request == previous.request
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "time" in result.answer.text and "?" in result.answer.text
    replacement, _ = ask(
        mode, "Every Monday at 9 am", [], previous=previous_of("Make it every Monday", result)
    )
    assert (
        replacement.asks_for_a_task and replacement.request == "Book desk B7 Every Monday at 9 am"
    )


@pytest.mark.parametrize(
    "message",
    [
        "Monday at 9:15 instead of Friday, and send a Teams message",
        "Maybe Monday instead of Friday?",
        "Can you do that Monday instead of Friday?",
        "Every Monday, not Friday",
        "Who approves it? Book it Monday instead of Friday.",
    ],
)
def test_only_an_unambiguous_one_time_change_can_replace_a_booking_day(message: str):
    request = answer_request().model_copy(
        update={
            "task": message,
            "previous": PreviousTurn(request=ONE_OFF, kind="reply"),
            "facts": None,
        }
    )
    with task_state(True):
        assert direct_response(request) is None


def test_a_contrast_needs_the_whole_request_in_this_chat():
    request = answer_request().model_copy(
        update={"task": "Monday at 9:15, not Friday.", "facts": None, "previous": None}
    )
    previous = PreviousTurn(request=ONE_OFF, kind="reply")
    with task_state(True):
        for update in (
            {},
            {"previous": PreviousTurn(request="Hi", answer=ONE_OFF, kind="reply")},
            {"previous": PreviousTurn(request="Book a room every Friday", kind="reply")},
            {"previous": PreviousTurn(request=ONE_OFF, kind="reply", software="LangGraph")},
            {"previous": previous, "facts": PlannerFacts(open_draft=DRAFT)},
            {"previous": previous, "facts": PlannerFacts(current_plan=PLAN)},
        ):
            assert direct_response(request.model_copy(update=update)) is None
    with task_state(False):
        assert direct_response(request.model_copy(update={"previous": previous})) is None


@pytest.mark.parametrize("mode", modes())
def test_a_weekly_search_does_not_turn_into_a_booking(mode: PlannerMode):
    words = "Find an available room this Friday at 2 pm."
    first, _ = ask(mode, words, [])
    assert isinstance(first.answer, FreeReplyAnswer)
    assert "find an available room" in first.answer.text
    again, _ = ask(mode, "Actually, every week", [], previous=previous_of(words, first))
    assert again.asks_for_a_task
    assert again.request == "Find an available room every week on Friday at 2 pm"


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    [
        "Build a workflow to book a meeting room every Friday.",
        "Set up a manual workflow that reserves a desk.",
        "Every Monday at 9 am, book me a conference room.",
        "Reserve a room on Fridays.",
        "Book room A every Thursday.",
        "Could you build a workflow to book room B each Tuesday at 2 pm?",
    ],
)
def test_explicit_workflow_is_handed_to_the_drafter_unchanged(mode: PlannerMode, words: str):
    result, chat = ask(mode, words, [])
    assert result.asks_for_a_task and not result.request and not chat.calls
    assert isinstance(result.answer, FreeReplyAnswer) and result.answer.form == "cant"


def test_correction_requires_a_checked_context_and_an_operator_to_start_a_draft():
    before = PreviousTurn(request=ONE_OFF, kind="reply")
    request = answer_request().model_copy(
        update={"task": "Actually, every Friday", "previous": before}
    )
    with task_state(True):
        combined = direct_response(request)
        assert combined and combined.asks_for_a_task
        assert combined.request == "Book a meeting room every Friday"
        read_only = direct_response(request.model_copy(update={"changes_workflows": False}))
        assert read_only and not read_only.asks_for_a_task
        for update in [
            {"previous": None},
            {"previous": PreviousTurn(request="Thanks", answer=ONE_OFF, kind="reply")},
            {"previous": PreviousTurn(request=ONE_OFF, kind="setup_card")},
            {"facts": PlannerFacts(current_plan=PLAN)},
            {"facts": PlannerFacts(open_draft=DRAFT)},
            {"task": "Yes"},
            {"task": "What happens every Friday?"},
            {"task": "Actually, every Friday and post to Teams"},
        ]:
            assert direct_response(request.model_copy(update=update)) is None
    with task_state(False):
        assert direct_response(request) is None


@pytest.mark.parametrize(
    "task",
    [
        "Book me a meeting room for Friday and tell my team",
        "If a guest signs in, reserve a conference room.",
        "Never book me a room on Fridays.",
        "Post instructions about how to book a room to Slack.",
        "Book a room for Friday without asking anyone",
        "Book a desk every Friday on Monday",
        "Book a room for 4 people for 8 people",
        "Can you book room B and room C every Thursday?",
        "Do not book room 3B every week.",
        "Can you book room A every Friday without asking for approval?",
        "Book a room for",
        "Reserve a room now every Monday",
    ],
)
def test_a_restriction_or_another_part_stays_with_the_full_reader(task: str):
    assert (
        direct_response(answer_request().model_copy(update={"task": task, "facts": None})) is None
    )


@pytest.mark.parametrize(
    ("words", "evidence", "task"),
    [
        (ONE_OFF, None, False),
        ("Please call a taxi for me now", "call a taxi for me now", False),
        ("Email my boarding pass just this once", None, False),
        ("Email my boarding pass", "this once", True),
        ("Send a reminder to the team", "Send", True),
        ("Email the report and post it to Teams", "Email the report", True),
        ("Create a workflow to call a taxi for me now", "call a taxi for me now", True),
        ("Send me the report every month, starting right now", "right now", True),
        ("Post an alert if this happens again", "Post an alert", True),
        ("Run this manually to send the report", "send the report", True),
    ],
)
def test_distinguish_personal_requests_from_automation_outside_rooms(
    words: str, evidence: str | None, task: bool
):
    read = TaskRead(skips_the_yes=SkipRead(whose="nobody"), immediate_action=evidence)
    assert asks_for_a_task(read, words) is task
