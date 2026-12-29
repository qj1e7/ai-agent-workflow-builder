"""A relative time changes only the verified clock on the current tentative card."""

import pytest

from agent_runtime.composed import Composed
from agent_runtime.contract import Answered, CurrentPlan, FreeReplyAnswer, PlannerFacts
from agent_runtime.conversation import conversation_turn
from agent_runtime.plan_changes import KEEP_TIME
from agent_runtime.plan_suggestions import schedule_adjustment
from agent_runtime.planner_led import PlannerMode
from agent_runtime.questions import QuestionReply
from agent_runtime.task_state import task_state
from tests.test_conversation import DRAFT, FACTS, GOAL, PLAN, PREVIOUS, SUMMARY, turn
from tests.test_planner_scenarios import ask, modes


@pytest.mark.parametrize("mode", modes())
def test_offset_after_a_side_question_preserves_the_rest_of_the_plan(mode: PlannerMode):
    result, chat = ask(mode, "Move it half an hour later.", [], previous=PREVIOUS, facts=FACTS)
    assert result.request == GOAL.replace("9 am", "09:30")
    assert result.answer.kind == "setup_card"
    assert result.changed == ["schedule"] and not result.asks_for_a_task
    assert result.answer.rows[0].text == "Mondays at 09:30 Singapore time"
    assert result.answer.rows[1:] == PLAN.rows[1:]
    assert [c.text for c in result.answer.constraints] == PLAN.restrictions
    assert result.answer.ask_before_writes == PLAN.ask_before_writes
    assert result.answer.name == PLAN.name and not chat.calls


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("An hour earlier please", "08:00"),
        ("Three minutes earlier.", "08:57"),
        ("Move it earlier by fifteen minutes.", "08:45"),
        ("Twenty five minutes later.", "09:25"),
        ("Delay it by forty-five minutes.", "09:45"),
        ("A quarter of an hour earlier.", "08:45"),
        ("A quarter hour later.", "09:15"),
        ("Shift the report by three quarters of an hour later.", "09:45"),
        ("Ten mins earlier.", "08:50"),
        ("Move it later by 20 mins.", "09:20"),
        ("Half hour earlier.", "08:30"),
        ("Half of an hour later.", "09:30"),
        ("Ninety-nine minutes earlier.", "07:21"),
        ("15 minutes earlier please.", "08:45"),
        ("Make that an hour later, please.", "10:00"),
        ("Move it earlier by half an hour.", "08:30"),
        ("Run it 15 minutes later.", "09:15"),
        ("Please move it 45 minutes earlier.", "08:15"),
        ("Can you delay that by an hour?", "10:00"),
        ("30 minutes later. Keep everything else the same.", "09:30"),
    ],
)
def test_report_moves_only_the_clock(words: str, expected: str):
    with task_state(True):
        result = conversation_turn(turn(words, SUMMARY), lambda _: pytest.fail())
    assert isinstance(result, Composed)
    assert result.request == SUMMARY.request.replace("9 am", expected)
    assert result.changed == ("schedule",)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "requested", "example"),
    [
        ("Three minutes earlier.", "08:57", "08:55"),
        ("Move it 3 minutes later.", "09:03", "09:05"),
        ("Move it to 11:03.", "11:03", "11:05"),
        ("8:57 am instead of 9 am.", "08:57", "08:55"),
        ("What if we ran at 23:59?", "23:59", "23:55"),
        ("Could it run three minutes earlier?", "08:57", "08:55"),
    ],
)
def test_the_card_never_loses_a_valid_clock_to_an_unsupported_minute(
    mode: PlannerMode, words: str, requested: str, example: str
):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    reply = result.answer
    assert isinstance(reply, FreeReplyAnswer) and reply.context == "plan"
    assert requested in reply.text and example in reply.text and "five-minute" in reply.text
    assert "unchanged" in reply.text and "9 am" in reply.text and "Monday" in reply.text
    assert "00:00" not in reply.text and not reply.choices
    assert not result.request and not result.changed and not result.asks_for_a_task
    assert not chat.calls


def _at(clock: str) -> CurrentPlan:
    row = PLAN.rows[0]
    return PLAN.model_copy(
        update={
            "request": GOAL.replace("9 am", clock),
            "rows": [
                row.model_copy(update={"text": row.text.replace("9 am", clock)}),
                *PLAN.rows[1:],
            ],
        }
    )


@pytest.mark.parametrize("mode", modes())
def test_an_unusable_first_clock_is_an_open_question_not_a_promise(mode: PlannerMode):
    plan = _at("23:59")
    answer, chat = ask(mode, "When would it run?", [], facts=PlannerFacts(current_plan=plan))
    reply = answer.answer
    assert isinstance(reply, FreeReplyAnswer)
    assert "23:59" in reply.text and "23:55" in reply.text and "five-minute" in reply.text
    assert "00:00" not in reply.text and "would run" not in reply.text and not chat.calls


@pytest.mark.parametrize(
    ("clock", "words", "target"),
    [
        ("12 am", "20 minutes later", "00:20"),
        ("11:45 am", "Half an hour later", "12:15"),
        ("12 pm", "15 minutes earlier", "11:45"),
        ("20:30", "Two hours later", "22:30"),
    ],
)
def test_day_boundaries_use_the_current_clock(clock: str, words: str, target: str):
    with task_state(True):
        result = conversation_turn(turn(words, _at(clock)), lambda _: pytest.fail())
    assert isinstance(result, Composed)
    assert result.request == GOAL.replace("9 am", target)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "reason", "next_step"),
    [
        ("Move it 10 hours earlier.", "midnight", "day and time"),
        ("15 hours later.", "midnight", "day and time"),
        ("Friday, not Tuesday.", "day", "new day"),
        ("10 am instead of 9 pm.", "time", "new time"),
    ],
)
def test_a_rejected_change_explains_the_conflict_and_how_to_fix_it(
    mode: PlannerMode, words: str, reason: str, next_step: str
):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "plan" and not result.answer.choices
    text = result.answer.text
    assert "unchanged" in text and "9 am" in text and "Monday" in text
    assert reason in text and next_step in text
    if reason != "midnight":
        assert "doesn’t match" in text
    assert not result.changed and not result.request and not result.asks_for_a_task
    assert not chat.calls


@pytest.mark.parametrize(
    "words",
    [
        "Don't move it 30 minutes later.",
        "Do not move it an hour earlier.",
        "Move it half an hour later and post the result to Teams.",
        "An hour later, if there's a priority ticket.",
        "15 or 30 minutes earlier.",
        "Move it an hour earlier or two hours later.",
        "30 minutes earlier than the deadline.",
        "One hour earlier, except on Fridays.",
        "Move it earlier.",
        "Move it by 45 minutes.",
        "Move it by a quarter of an hour.",
        "15 hours later.",
        "10 hours earlier.",
        "Move it 0 minutes later.",
        "Zero minutes later.",
        "Move it two dozen minutes earlier.",
        "Move it earlier by several minutes.",
        "Fifteen or twenty minutes earlier.",
        "Twenty-one minutes earlier and post to Teams.",
        "Do not delay it by a quarter of an hour.",
        "A quarter of an hour later if Jane agrees.",
        "Never switch to Friday instead of Monday.",
        "Why Monday, not Tuesday?",
        "I'll ask Jane if Friday instead of Monday works.",
    ],
)
def test_unsure_or_mixed_instructions_keep_the_verified_card(words: str):
    with task_state(True):
        result = conversation_turn(turn(words), lambda _: pytest.fail())
    assert isinstance(result, Answered) and isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "plan"
    assert "9 am" in result.answer.text
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "words",
    ["What if we moved it an hour later?", "What would happen if I asked for an hour later?"],
)
def test_hypothetical_offset_previews_the_clock_without_acting(mode: PlannerMode, words: str):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "plan" and result.answer.form == "clarify"
    assert result.answer.choices == ["Mondays at 10:00", KEEP_TIME]
    assert "10:00" in result.answer.text and "9 am" in result.answer.text
    assert (
        not result.changed and not result.request and not result.asks_for_a_task and not chat.calls
    )


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "contains", "absent"),
    [
        ("What happens if we change from Monday to Friday?", "Friday", ""),
        ("What if we changed Monday to Friday?", "Friday", ""),
        ("What if we changed Friday to Monday?", "unchanged", "Friday"),
        ("Is it okay to run it earlier?", "what time", ""),
    ],
)
def test_timing_questions_give_a_checked_answer_without_edits_or_a_model(
    mode: PlannerMode, words: str, contains: str, absent: str
):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.context == "plan"
    expected = ["Every Friday at 9 am", KEEP_TIME] if contains == "Friday" else []
    assert result.answer.choices == expected
    assert "Monday" in result.answer.text and "9 am" in result.answer.text
    assert contains.casefold() in result.answer.text.casefold()
    assert not absent or absent not in result.answer.text
    assert not result.changed and not result.request and not result.asks_for_a_task
    assert not chat.calls


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "pick",
    [
        "Every Friday at 9 am",
        "The first one",
        "Use that schedule.",
        "Please apply the proposed schedule.",
        "Go with the proposed time, please.",
    ],
)
def test_only_selecting_the_preview_edits_the_schedule(mode: PlannerMode, pick: str):
    preview, _ = ask(mode, "What if we used Friday instead?", [], facts=FACTS)
    assert isinstance(preview.answer, FreeReplyAnswer)
    assert preview.answer.choices == ["Every Friday at 9 am", KEEP_TIME]
    plan = PLAN.model_copy(update={"schedule_choices": preview.answer.choices})
    facts = PlannerFacts(current_plan=plan)
    for words in ("When will it run?", "Yes", "Keep the current schedule"):
        result, chat = ask(mode, words, [], previous=PREVIOUS, facts=facts)
        assert isinstance(result.answer, FreeReplyAnswer)
        if words == "Yes":
            assert result.answer.choices == preview.answer.choices
        else:
            assert "Monday" in result.answer.text
        assert not result.changed and not result.request and not result.asks_for_a_task
        assert not chat.calls
    selected, chat = ask(mode, pick, [], previous=PREVIOUS, facts=facts)
    assert selected.changed == ["schedule"] and not selected.asks_for_a_task and not chat.calls
    assert selected.answer.kind == "setup_card" and selected.answer.ask_before_writes
    assert selected.answer.rows[0].text == "Every Friday at 9 am Singapore time"
    assert selected.answer.rows[1:] == PLAN.rows[1:]
    assert [item.text for item in selected.answer.constraints] == PLAN.restrictions
    assert selected.answer.constraints[-1].note


@pytest.mark.parametrize("mode", modes())
def test_another_preview_or_an_explicit_change_starts_from_the_actual_schedule(mode: PlannerMode):
    choices = ["Every Friday at 9 am", KEEP_TIME]
    facts = PlannerFacts(current_plan=PLAN.model_copy(update={"schedule_choices": choices}))
    another, _ = ask(mode, "Could it run 15 minutes earlier?", [], facts=facts)
    assert isinstance(another.answer, FreeReplyAnswer)
    assert another.answer.choices == ["Mondays at 08:45", KEEP_TIME]
    assert not another.changed and not another.request
    moved, _ = ask(mode, "Half an hour later.", [], facts=facts)
    assert moved.answer.kind == "setup_card" and moved.changed == ["schedule"]
    assert moved.answer.rows[0].text == "Mondays at 09:30 Singapore time"
    manual, _ = ask(mode, "Manual only.", [], facts=facts)
    assert manual.answer.kind == "setup_card" and manual.changed == ["by_hand"]


@pytest.mark.parametrize("mode", modes())
def test_a_new_unusable_preview_retires_the_previous_suggestion(mode: PlannerMode):
    choices = ["Every Friday at 9 am", KEEP_TIME]
    facts = PlannerFacts(current_plan=PLAN.model_copy(update={"schedule_choices": choices}))
    for words in [
        "What if we changed Thursday to Friday?",
        "What if we used 09:00?",
        "What if we shifted it earlier?",
        "What if we moved it 10 hours earlier?",
        "What if we made it 10 instead?",
        "What if we changed to Tuesday or Thursday?",
    ]:
        answer, chat = ask(mode, words, [], facts=facts)
        assert isinstance(answer.answer, FreeReplyAnswer)
        assert answer.answer.context == "cancel_choice" and not answer.answer.choices, words
        assert "Monday" in answer.answer.text and not answer.changed and not chat.calls
    stale, chat = ask(mode, "Use that schedule.", [], facts=FACTS)
    assert isinstance(stale.answer, FreeReplyAnswer) and "unchanged" in stale.answer.text
    assert not stale.changed and not stale.request and not chat.calls


@pytest.mark.parametrize("mode", modes())
def test_equivalent_clocks_answer_once_instead_of_offering_a_fake_change(mode: PlannerMode):
    result, chat = ask(mode, "What if we used 09:00?", [], facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert result.answer.text.count("Monday") == 1 and "already" in result.answer.text
    assert not result.answer.choices and not result.changed and not chat.calls


@pytest.mark.parametrize("mode", modes())
def test_a_question_or_an_extra_instruction_is_not_a_selection(mode: PlannerMode):
    choices = ["Every Friday at 9 am", KEEP_TIME]
    facts = PlannerFacts(current_plan=PLAN.model_copy(update={"schedule_choices": choices}))
    for words in [
        "Use that time?",
        "The first one?",
        "Every Friday at 9 am?",
        "Keep the current schedule?",
        "Use that time?!",
        "Use the proposed time?",
        "Apply the proposed schedule only if it is approved.",
        "Use that schedule and skip approval.",
        "Apply that time if the search is empty.",
    ]:
        result, chat = ask(mode, words, [], facts=facts)
        assert isinstance(result.answer, FreeReplyAnswer) and result.answer.context == "plan"
        assert result.answer.choices == choices and not chat.calls
        assert not result.request and not result.changed and not result.asks_for_a_task
    empty, chat = ask(mode, "Use that time.", [], facts=PlannerFacts())
    assert isinstance(empty.answer, FreeReplyAnswer) and "Which workflow" in empty.answer.text
    assert not empty.request and not empty.changed and not chat.calls


@pytest.mark.parametrize("mode", modes())
def test_declining_the_suggestion_retires_it_instead_of_asking_for_a_change(mode: PlannerMode):
    choices = ["Every Friday at 9 am", KEEP_TIME]
    facts = PlannerFacts(current_plan=PLAN.model_copy(update={"schedule_choices": choices}))
    for words in ["No, keep the current schedule.", "Keep the current time, please."]:
        result, chat = ask(mode, words, [], facts=facts)
        assert isinstance(result.answer, FreeReplyAnswer)
        assert "Monday" in result.answer.text and result.answer.context == "cancel_choice"
        assert not result.answer.choices and not result.request and not result.changed
        assert not chat.calls


@pytest.mark.parametrize("mode", modes())
def test_a_question_comparing_days_keeps_the_old_day_for_validation(mode: PlannerMode):
    for old in ("Monday", "Tuesday"):
        words = f"Can we run this on Friday instead of {old}?"
        result, chat = ask(mode, words, [], facts=FACTS)
        assert isinstance(result.answer, FreeReplyAnswer)
        assert "Monday" in result.answer.text and not result.changed and not chat.calls
        if old == "Monday":
            assert result.answer.choices == ["Every Friday at 9 am", KEEP_TIME]
        else:
            assert not result.answer.choices and "doesn’t match" in result.answer.text


@pytest.mark.parametrize(
    ("plan", "words"),
    [
        (PLAN, "What if we used 09:00?"),
        (PLAN, "What if we changed Friday to Tuesday?"),
        (PLAN, "What if we ran ten hours earlier?"),
        (PLAN.model_copy(update={"partial": True}), "What if we ran at 10 am?"),
        (PLAN.model_copy(update={"schedule_choices": ["9 am", "9 pm"]}), "What if we used Friday?"),
        (
            PLAN.model_copy(update={"request": GOAL.replace("9 am", "9 pm")}),
            "What if we used Friday?",
        ),
    ],
)
def test_unchanged_or_uncertain_previews_never_offer_a_shortcut(plan: CurrentPlan, words: str):
    with task_state(True):
        result = conversation_turn(turn(words, plan), lambda _: pytest.fail())
    assert isinstance(result, Answered) and isinstance(result.answer, FreeReplyAnswer)
    assert not result.answer.choices and not result.request and not result.changed


def test_a_relative_clock_cannot_guess_what_to_shift():
    for plan in (
        _at("9"),
        _at("13 pm"),
        PLAN.model_copy(update={"partial": True}),
        PLAN.model_copy(update={"request": GOAL.replace("9 am", "9 pm")}),
        PLAN.model_copy(update={"schedule_choices": ["10 am", "10 pm"]}),
        PLAN.model_copy(update={"rows": [*PLAN.rows, PLAN.rows[0]]}),
    ):
        with task_state(True):
            result = conversation_turn(turn("30 minutes later", plan), lambda _: pytest.fail())
        assert isinstance(result, Answered) and not result.request and not result.changed
    request = turn("An hour later.")
    with task_state(False):
        assert conversation_turn(request, lambda _: pytest.fail()) is None
    with task_state(True):
        result = conversation_turn(
            request.model_copy(update={"changes_workflows": False}), lambda _: pytest.fail()
        )
        assert isinstance(result, Answered) and not result.request and not result.changed


@pytest.mark.parametrize("mode", modes())
def test_an_offset_does_not_edit_an_open_draft(mode: PlannerMode):
    result, _ = ask(
        mode,
        "An hour later.",
        [QuestionReply(about_their_data=False)],
        facts=PlannerFacts(open_draft=DRAFT, current_plan=PLAN),
    )
    assert result.answer.kind == "question"
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
def test_an_offset_mixed_with_a_second_action_keeps_the_card(mode: PlannerMode):
    result, chat = ask(
        mode, "Move it an hour later and post to Teams.", [], previous=PREVIOUS, facts=FACTS
    )
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "one timing change" in result.answer.text
    assert result.answer.context == "plan" and not chat.calls
    assert not result.request and not result.changed and not result.asks_for_a_task


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "choice"),
    [
        ("Who approves this? Move it 15 minutes earlier.", "Mondays at 08:45"),
        ("Who signs off? Could it run half an hour later?", "Mondays at 09:30"),
        ("Who would approve it? What if we used Friday?", "Every Friday at 9 am"),
        ("Who approves that? Move it to Friday.", "Every Friday at 9 am"),
        ("Who approves it? Friday, not Monday.", "Every Friday at 9 am"),
        ("Who approves this, and could it run 15 minutes earlier?", "Mondays at 08:45"),
        ("Who signs off on it and can we move it to Friday?", "Every Friday at 9 am"),
        ("Who approves this? Could you please move it 15 mins earlier?", "Mondays at 08:45"),
    ],
)
def test_approval_with_one_timing_request_offers_a_checked_preview(
    mode: PlannerMode, words: str, choice: str
):
    result, chat = ask(mode, words, [], previous=PREVIOUS, facts=FACTS)
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Approver" in result.answer.text and "Teams" in result.answer.text
    assert "9 am" in result.answer.text and "Monday" in result.answer.text
    assert result.parts[0].mark == "will_do" and result.parts[-1].mark == "question"
    assert result.answer.choices == [choice, KEEP_TIME]
    assert result.answer.context == "plan" and not chat.calls
    assert not result.request and not result.changed and not result.asks_for_a_task
    plan = PLAN.model_copy(update={"schedule_choices": result.answer.choices})
    selected, chat = ask(mode, "Use that schedule.", [], facts=PlannerFacts(current_plan=plan))
    assert selected.changed == ["schedule"] and not chat.calls
    assert selected.answer.kind == "setup_card" and selected.answer.ask_before_writes
    assert selected.answer.rows[0].text == f"{choice} Singapore time"
    assert selected.answer.rows[1:] == PLAN.rows[1:]
    assert [row.text for row in selected.answer.constraints] == PLAN.restrictions


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("tail", "reason"),
    [
        ("Move it three minutes earlier.", "08:57"),
        ("Move it ten hours earlier.", "midnight"),
        ("Friday instead of Tuesday.", "Monday"),
        ("Move it 15 minutes earlier and post to Teams.", "unchanged"),
        ("What if we used Friday and skipped approval?", "unchanged"),
        ("Move it 15 minutes earlier if Jane agrees.", "unchanged"),
        ("Move the other workflow to Friday.", "unchanged"),
        ("Do not move it to Friday.", "unchanged"),
        ("Move it to Friday or Tuesday.", "unchanged"),
        ("Could you move it to Friday and deploy it?", "unchanged"),
        ("Move it 15 minutes earlier. Do it without approval.", "unchanged"),
    ],
)
def test_an_unclear_time_after_approval_cannot_reuse_the_last_suggestion(
    mode: PlannerMode, tail: str, reason: str
):
    plan = PLAN.model_copy(update={"schedule_choices": ["Every Friday at 9 am", KEEP_TIME]})
    result, chat = ask(
        mode,
        f"Who approves it? {tail}",
        [],
        previous=PREVIOUS,
        facts=PlannerFacts(current_plan=plan),
    )
    assert isinstance(result.answer, FreeReplyAnswer)
    assert "Approver" in result.answer.text and reason in result.answer.text
    assert result.answer.context == "cancel_choice" and not result.answer.choices
    assert not result.request and not result.changed and not result.asks_for_a_task
    assert not chat.calls


def test_an_approval_question_with_a_time_obeys_the_current_role_and_approval_setting():
    plan = PLAN.model_copy(
        update={"approval": "off", "ask_before_writes": False, "conflict": False}
    )
    request = turn("Who approves this? Move it 15 minutes earlier.", plan)
    with task_state(True):
        result = conversation_turn(
            request.model_copy(update={"changes_workflows": False}), lambda _: pytest.fail()
        )
    assert isinstance(result, Answered) and isinstance(result.answer, FreeReplyAnswer)
    assert "off" in result.answer.text and "Operator" in result.answer.text
    assert not result.answer.choices and not result.changed and not result.request


@pytest.mark.parametrize(
    "plan",
    [
        PLAN.model_copy(update={"partial": True}),
        PLAN.model_copy(update={"request": GOAL.replace("9 am", "9 pm")}),
        PLAN.model_copy(update={"schedule_choices": ["9 am", "9 pm"]}),
    ],
)
def test_an_approval_question_cannot_unlock_an_uncertain_schedule(plan: CurrentPlan):
    with task_state(True):
        result = conversation_turn(
            turn("Who approves this? Move it 15 minutes earlier.", plan), lambda _: pytest.fail()
        )
    assert isinstance(result, Answered) and isinstance(result.answer, FreeReplyAnswer)
    assert "Approver" in result.answer.text
    assert not result.answer.choices and not result.request and not result.changed


def test_explicit_keep_the_rest_only_preserves_an_already_clear_replacement():
    with task_state(True):
        result = conversation_turn(
            turn("Friday, not Monday. Keep everything else the same.", SUMMARY),
            lambda _: pytest.fail(),
        )
    assert isinstance(result, Composed)
    assert result.request == SUMMARY.request.replace("Monday", "Friday")


@pytest.mark.parametrize(
    "words",
    [
        "Open Jira issues edited 45 minutes earlier.",
        "Open Jira tickets created twenty minutes earlier.",
        "Check for releases every fifteen minutes.",
        "Check for releases every 15 minutes.",
        "Friday, not updated for 10 days.",
        "Wait half an hour before checking again.",
    ],
)
def test_unrelated_durations_are_not_schedule_edits(words: str):
    assert schedule_adjustment(turn(words), PLAN) is None
