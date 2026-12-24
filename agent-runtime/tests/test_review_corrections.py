"""A negotiated review should understand the same checked corrections as a setup card."""

import pytest

from agent_runtime.contract import DiscoveryContext, DiscoveryPlan, PlannerFacts
from agent_runtime.schedule_names import DAY_NAMES
from tests.test_discovery import REVIEW, ZONE, turn
from tests.test_planner_scenarios import C02_FIRST, ask, modes

MONDAY = REVIEW.model_copy(
    update={
        "day": "monday",
        "request": REVIEW.request.replace("weekday", "Monday"),
        "no_teams": True,
    }
)


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "day", "at"),
    [
        ("Friday, not Monday.", "friday", "09:00"),
        ("No, Fridays. Keep everything else.", "friday", "09:00"),
        ("Change it from 9 am to 10:30.", "monday", "10:30"),
        ("Move it 15 minutes earlier.", "monday", "08:45"),
        ("A quarter of an hour earlier.", "monday", "08:45"),
        ("Twenty-five minutes later.", "monday", "09:25"),
        ("An hour later, please.", "monday", "10:00"),
        ("Thursday at 3 pm instead of Monday at 09:00.", "thursday", "15:00"),
    ],
)
def test_only_the_reviewed_schedule_moves(mode, words, day, at):
    answer = turn(words, MONDAY, "notice", mode=mode)
    assert not answer.side
    assert answer.plan == MONDAY.model_copy(update={"day": day, "at": at})


@pytest.mark.parametrize(
    ("words", "contains"),
    [
        ("What if we moved that an hour later?", "10:00"),
        ("Could it run 15 minutes earlier?", "08:45"),
        ("What if we switched Monday to Friday?", "Friday"),
        ("What if we switched Tuesday to Friday?", "doesn’t match"),
        ("Friday instead of Tuesday.", "doesn’t match"),
        ("Change it from 8 am to 10 am.", "doesn’t match"),
        ("Move it 3 minutes earlier.", "five-minute"),
        ("Three minutes earlier.", "five-minute"),
        ("What if we ran ten hours earlier?", "midnight"),
        ("Could it run fifteen minutes earlier?", "08:45"),
        ("Fifteen minutes earlier and send it to Teams.", "unchanged"),
        ("Could it run 10 hours earlier?", "midnight"),
        ("What if we ran it at 10?", "10 pm"),
        ("Move it 15 minutes earlier and post to Teams.", "unchanged"),
        ("Friday, not Monday, and remove approval.", "unchanged"),
    ],
)
def test_a_preview_or_unsafe_change_does_not_rewrite_or_block_the_review(words, contains):
    answer = turn(words, MONDAY)
    assert answer.plan == MONDAY and answer.side
    assert contains in (answer.message or "")
    assert "09:00" in (answer.message or "")
    assert turn("yes", answer.plan).plan == MONDAY


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "day", "at"),
    [
        ("Could it run fifteen minutes earlier?", "monday", "08:45"),
        ("What if we switched Monday to Friday?", "friday", "09:00"),
        ("Can we run this on Friday instead of Monday?", "friday", "09:00"),
        ("What if we ran every weekday at 10:30?", "weekdays", "10:30"),
    ],
)
def test_the_offer_is_a_complete_schedule_only_and_round_trips(mode, words, day, at):
    preview = turn(words, MONDAY, "notice", mode=mode)
    assert preview.side and preview.plan == MONDAY
    assert preview.message and preview.message.count(ZONE) == 1
    assert preview.message.count(at) == (2 if at == "09:00" else 1)
    assert "09:00" in preview.message
    assert preview.schedule_preview is not None
    assert preview.schedule_preview.model_dump() == {"day": day, "at": at}
    command = f"{DAY_NAMES[day]} at {at}"
    picked = turn(command, preview.plan, "notice", mode=mode)
    assert picked.plan == MONDAY.model_copy(update={"day": day, "at": at})
    assert not picked.side and "schedule_preview" not in picked.model_dump()


@pytest.mark.parametrize(
    "words",
    [
        "What if we ran 3 minutes earlier?",
        "What if we moved it 10 hours earlier?",
        "What if we changed Tuesday to Friday?",
        "What if we ran Monday at 09:00?",
        "What if we ran at 10?",
        "Will you post to Teams?",
        "Remind me what we decided.",
        "Use that schedule.",
        "Move it 15 minutes earlier.",
    ],
)
def test_every_other_reply_has_no_schedule_to_select(words: str):
    assert "schedule_preview" not in turn(words, MONDAY).model_dump()


def test_nearby_times_belong_to_the_same_day_and_the_requested_clock():
    for words, expected, absent in [
        ("Three minutes earlier.", ["08:57", "08:55"], "09:05"),
        ("What if we ran at 23:59?", ["23:59", "23:55"], "00:00"),
    ]:
        result = turn(words, MONDAY)
        assert result.message and all(at in result.message for at in expected)
        assert absent not in result.message and result.schedule_preview is None
        assert result.plan == MONDAY and result.side


@pytest.mark.parametrize("mode", modes())
def test_general_jira_review_keeps_its_restrictions_through_questions_and_edits(mode):
    first, chat = ask(
        mode,
        C02_FIRST,
        [],
        facts=PlannerFacts(discovery=DiscoveryContext(zone=ZONE)),
    )
    assert not chat.calls and first.discovery is not None
    plan = turn("Call it Weekly review.", first.discovery.plan, mode=mode).plan
    assert plan.day == "manual" and plan.no_teams and not plan.issues
    notice = turn("Will you post to Teams?", plan, mode=mode)
    assert notice.side and notice.plan == plan
    assert "no Teams posts" in (notice.message or "")
    assert "checkbox" not in (notice.message or "")
    friday = turn("Actually, Fridays at 9 am Singapore time.", plan, mode=mode).plan
    monday = turn("No, Mondays. Keep everything else.", friday, mode=mode).plan
    assert monday.day == "monday" and monday.at == "09:00" and not monday.issues
    changed = turn("Move it half an hour later.", monday, mode=mode).plan
    assert changed.day == "monday" and changed.at == "09:30"
    assert changed.no_teams and not changed.issues
    assert changed.request.count("Monday") == 1
    assert all(word not in changed.request for word in ("..", "Friday", "09:00", "Manual"))
    for phrase in ["KAN", "Ask before creating it", "Never post to Teams", "Weekly review"]:
        assert phrase in changed.request


@pytest.mark.parametrize("mode", modes())
def test_a_teams_delivery_question_is_not_a_new_delivery_instruction(mode):
    for plan in (MONDAY, REVIEW):
        for words in [
            "Will you post to Teams?",
            "Will you post to Teams",
            "Will you send anything to Teams?",
            "Will it send a notice to Teams?",
        ]:
            reply = turn(words, plan, mode=mode)
            assert reply.plan == plan and reply.side and "notice" in (reply.message or "")
    combined = turn("Will you post to Teams? Every Friday instead.", MONDAY, mode=mode)
    assert not combined.side and combined.plan == MONDAY.model_copy(update={"day": "friday"})


@pytest.mark.parametrize("mode", modes())
def test_no_offer_is_reconstructed_from_an_old_review_or_the_word_proposed(mode):
    for words in [
        "Please apply the proposed schedule.",
        "Go with the proposed time, please.",
        "Use the proposed time?",
    ]:
        reply = turn(words, MONDAY, "notice", mode=mode)
        assert reply.side and reply.plan == MONDAY and reply.schedule_preview is None
        assert "Which day and time" in (reply.message or "")


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "day", "at"),
    [
        ("Who approves this? Could it run 15 minutes earlier?", "monday", "08:45"),
        ("Who approves this, and could it run 15 minutes earlier?", "monday", "08:45"),
        ("Who signs off and what if we used Friday?", "friday", "09:00"),
        ("Who signs off on it and can we move it to Friday?", "friday", "09:00"),
    ],
)
def test_approval_question_and_timing_preview_both_get_an_answer(mode, words, day, at):
    result = turn(words, MONDAY, mode=mode)
    assert result.side and result.plan == MONDAY and result.schedule_preview
    assert result.schedule_preview.day == day and result.schedule_preview.at == at
    assert result.message and "Approver" in result.message and at in result.message
    assert "09:00" in result.message


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    ("words", "reason"),
    [
        ("Who approves it? Could it run three minutes earlier?", "five-minute"),
        ("Who signs off, and could it run ten hours earlier?", "midnight"),
        ("Who approves it? Move it to Friday and post to Teams.", "unchanged"),
        ("Who approves this and can we move it to Friday or Tuesday?", "unchanged"),
        ("Who approves it? Move it 15 minutes earlier if Jane agrees.", "unchanged"),
    ],
)
def test_approval_and_an_unusable_time_preserve_the_review(mode, words, reason):
    result = turn(words, MONDAY, mode=mode)
    assert result.side and result.plan == MONDAY and not result.schedule_preview
    assert result.message and "Approver" in result.message and reason in result.message


@pytest.mark.parametrize(
    "partial",
    [
        MONDAY.model_copy(update={"day": "manual", "at": None}),
        MONDAY.model_copy(update={"ambiguous_time": "9", "at": None}),
        MONDAY.model_copy(update={"issues": {"schedule": "Pick one time."}}),
    ],
)
def test_no_clock_is_guessed_without_a_clear_current_schedule(partial: DiscoveryPlan):
    answer = turn("Move it 15 minutes earlier.", partial)
    assert answer.side and answer.plan == partial and "unchanged" in (answer.message or "")


@pytest.mark.parametrize(
    "words",
    [
        "Remind me what we decided.",
        "Can you remind me what we agreed on?",
        "What did we settle on?",
    ],
)
def test_a_recap_uses_the_platform_details_and_keeps_the_current_review(words: str):
    answer = turn(words, MONDAY)
    assert answer.side and answer.plan == MONDAY and answer.message is None


def test_a_side_question_and_a_separate_change_are_both_understood():
    result = turn("Who approves this? Move it 15 minutes earlier.", MONDAY)
    assert not result.side and result.plan == MONDAY.model_copy(update={"at": "08:45"})
    assert result.message and "Approver" in result.message
    preview = turn("What if we moved it an hour later?", result.plan)
    assert preview.side and preview.plan == result.plan
    assert preview.message and "09:45" in preview.message
    vague = turn("Use that schedule.", preview.plan)
    assert vague.side and vague.plan == result.plan and "day and time" in (vague.message or "")
    applied = turn("Every Monday at 09:45.", vague.plan)
    assert not applied.side and applied.plan == MONDAY.model_copy(update={"at": "09:45"})
