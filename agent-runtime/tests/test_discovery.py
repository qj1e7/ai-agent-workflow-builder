"""A simulated platform sends back only the last interpretation and its next question."""

from itertools import permutations

import pytest

from agent_runtime.contract import (
    DiscoveryContext,
    DiscoveryPlan,
    DiscoveryReading,
    PlannerFacts,
    QuestionAnswer,
)
from agent_runtime.planner_led import PlannerMode
from tests.test_planner_scenarios import ask, modes

ZONE = "Asia/Singapore"
WATCH = "Watch Kubernetes for new releases."
TICKET = "Open a Jira ticket. Ask an Approver before creating it."
COMPLETE = (
    "Check Kubernetes releases every weekday at 9 am Singapore time. "
    "Create a Jira ticket in KAN after approval."
)
REVIEW = DiscoveryPlan(
    kind="release",
    request=COMPLETE,
    subject="Kubernetes",
    outcome="ticket",
    project="KAN",
    ask=True,
    day="weekdays",
    at="09:00",
)


def turn(
    text: str,
    plan: DiscoveryPlan | None = None,
    field: str | None = None,
    *,
    mode: PlannerMode = "rules",
    reads: tuple[object, ...] = (),
) -> DiscoveryReading:
    facts = PlannerFacts(discovery=DiscoveryContext(plan=plan, zone=ZONE, field=field))
    result, chat = ask(mode, text, reads, facts=facts)
    assert result.discovery is not None, result.answer
    assert isinstance(result.answer, QuestionAnswer)
    assert not result.asks_for_a_task
    assert len(chat.calls) == len(reads)
    return result.discovery


@pytest.mark.parametrize("mode", modes())
def test_release_goal_needs_an_outcome_and_all_answers_can_arrive_together(mode: PlannerMode):
    start = turn(WATCH, mode=mode).plan
    assert start == DiscoveryPlan(kind="release", request=WATCH, subject="Kubernetes")
    choice = turn(TICKET, start, "outcome", mode=mode).plan
    assert choice.outcome == "ticket" and choice.ask is True and choice.project is None
    picked = turn("Use KAN. Every weekday at 9 am Singapore time.", choice, "project", mode=mode)
    assert picked.plan == REVIEW.model_copy(update={"request": WATCH})
    assert turn(COMPLETE, mode=mode).plan == REVIEW


@pytest.mark.parametrize(
    "answers",
    list(
        permutations(
            ["Create a Jira ticket in KAN.", "Weekdays at 09:00.", "Ask for approval first."]
        )
    ),
)
def test_facts_are_independent_of_order(answers: tuple[str, ...]):
    assert turn(" ".join((WATCH, *answers))).plan.model_dump(exclude={"request"}) == (
        REVIEW.model_dump(exclude={"request"})
    )


@pytest.mark.parametrize(
    "text",
    [
        "Can you explain what this workflow does?",
        "What have we got so far?",
        "Show me the plan.",
        "Can you summarise it?",
        "When will it run?",
        "Which project did I choose?",
    ],
)
def test_a_recap_leaves_the_reply_to_the_platform_with_the_checked_values(text: str):
    answer = turn(text, REVIEW)
    assert answer.side and answer.message is None and answer.plan == REVIEW


def test_a_recap_question_does_not_eat_a_correction_or_authorize_a_draft():
    answer = turn("What do we have so far? Every Friday instead.", REVIEW)
    assert not answer.side
    assert answer.plan == REVIEW.model_copy(update={"day": "friday"})
    question = turn("Would Friday work instead?", REVIEW)
    assert question.side and question.plan == REVIEW
    assert "Friday" in (question.message or "") and "change" in (question.message or "")


def test_side_question_preserves_ambiguous_time_and_pm_resolves_it():
    plan = turn("KAN. Weekdays at 9.", turn(WATCH + " " + TICKET).plan, "project").plan
    assert plan.at is None and plan.ambiguous_time == "9"
    side = turn("Will this create a ticket now?", plan, "half")
    assert side.side and side.plan == plan and "draft" in (side.message or "").lower()
    answer = turn("pm", side.plan, "half").plan
    assert answer.at == "21:00" and answer.ambiguous_time is None


@pytest.mark.parametrize(
    "text",
    [
        "yes",
        "Looks good",
        "Create draft",
        "Approve",
        "Go ahead",
        "Yes, go ahead.",
        "Yes, create the draft.",
        "Looks good, please proceed.",
        "Go ahead and create the draft.",
    ],
)
def test_confirmation_in_chat_has_no_effect(text: str):
    answer = turn(text, REVIEW)
    assert answer.side and answer.plan == REVIEW and "draft" in (answer.message or "").lower()


def test_an_acknowledgement_cannot_hide_a_correction():
    answer = turn("Yes, but Mondays instead.", REVIEW)
    assert not answer.side and answer.plan == REVIEW.model_copy(update={"day": "monday"})
    excluded = turn("Yes, but every weekday except Mondays.", REVIEW)
    assert not excluded.side and "schedule" in excluded.plan.issues


def test_try_again_rechecks_the_connection_without_changing_the_plan():
    answer = turn("Try again", REVIEW, "connection")
    assert answer == DiscoveryReading(plan=REVIEW)


def test_correcting_the_trigger_with_no_keeps_the_approval_decision():
    monday = REVIEW.model_copy(update={"day": "monday"})
    answer = turn("No, make it manual.", monday)
    assert not answer.side and answer.plan == monday.model_copy(
        update={"day": "manual", "at": None}
    )


@pytest.mark.parametrize(
    ("opening", "reply", "approval"),
    [
        (
            "I want to keep track of new Kubernetes releases.",
            "raise a jira ticket in MOCK and get approval before creating it",
            True,
        ),
        ("Can you monitor Kubernetes releases?", "Can you open a ticket for me in MOCK?", None),
    ],
)
def test_a_polite_ticket_request_keeps_the_project_and_only_an_explicit_approval_choice(
    opening: str, reply: str, approval: bool | None
):
    watch = turn(opening).plan
    assert watch == DiscoveryPlan(kind="release", request=opening, subject="Kubernetes")
    answer = turn(reply, watch, "outcome")
    assert not answer.side and answer.plan == watch.model_copy(
        update={"outcome": "ticket", "project": "MOCK", "ask": approval}
    )


def test_polite_ticket_wording_does_not_absorb_other_requirements_or_side_questions():
    watch = turn(WATCH).plan
    side = turn("Will this open a ticket for me in MOCK?", watch, "outcome")
    assert side.side and side.plan == watch
    extra = turn("Can you open a ticket for me in MOCK and assign it to Sam?", watch, "outcome")
    assert extra.plan.project == "MOCK" and "extra" in extra.plan.issues
    guarded = turn("Get approval before sending the report.", REVIEW).plan
    assert "unread" in guarded.issues


def test_an_explicit_repository_correction_only_replaces_the_source():
    before = REVIEW.model_copy(update={"subject": "Redis"})
    changed = turn("No, I meant kubernetes/kubernetes.", before)
    assert changed.plan == before.model_copy(update={"subject": "kubernetes/kubernetes"})


def test_setting_up_a_release_workflow_keeps_qualified_releases_blocked():
    task = "Set up a workflow to check Kubernetes releases and open a Jira ticket for new releases."
    assert turn(task).plan == DiscoveryPlan(
        kind="release", request=task, subject="Kubernetes", outcome="ticket"
    )
    filtered = turn(task.replace("for new releases", "for only major releases")).plan
    assert "filter" in filtered.issues


def test_corrections_only_change_the_named_field():
    monday = turn("Actually, Mondays instead.", REVIEW).plan
    assert monday == REVIEW.model_copy(update={"day": "monday"})
    changed = turn("Actually, use OPS instead.", monday).plan
    assert changed == monday.model_copy(update={"project": "OPS"})
    assert turn("6pm", changed).plan == changed.model_copy(update={"at": "18:00"})
    assert turn("At 0930 SGT", changed).plan == changed.model_copy(update={"at": "09:30"})
    manual = turn("Only run it manually", changed).plan
    assert manual == changed.model_copy(update={"day": "manual", "at": None})


def test_negatives_and_approval_notice_are_independent():
    restricted = turn(COMPLETE + " Never post to Teams.").plan
    assert restricted == REVIEW.model_copy(update={"request": restricted.request, "no_teams": True})
    assert turn("Yes", restricted, "notice").plan == restricted
    assert turn("Only allow the approval notice.", restricted, "notice").plan == restricted
    assert turn("Allow Teams messages for approval only.", restricted, "notice").plan == restricted
    assert turn("Do not create tickets without approval.", restricted, "notice").plan == restricted
    no_step = turn("Keep the restriction and remove the approval step.", restricted, "notice")
    assert no_step.plan == restricted.model_copy(update={"ask": False})


def test_notification_and_ticket_order_are_separate_decisions():
    watch = turn(WATCH).plan
    both = turn(
        "Create a Jira ticket in OPS after approval and notify the team in Teams. "
        "Every Friday at 3 pm.",
        watch,
        "outcome",
    ).plan
    assert both.outcome == "both" and both.ask is True and not both.team_channel
    assert not both.after_ticket and both.at == "15:00" and both.day == "friday"
    ordered = turn("Only after Jira creates the ticket.", both, "sequence").plan
    assert ordered == both.model_copy(update={"after_ticket": True})
    agreed = turn("Use the configured team channel.", ordered, "channel").plan
    assert agreed == ordered.model_copy(update={"team_channel": True})
    removed = turn("Remove the Teams update.", agreed).plan
    assert removed.outcome == "ticket" and not removed.after_ticket and not removed.team_channel
    assert removed.ask is True and removed.project == "OPS"


def test_notification_only_and_an_unchecked_channel():
    plan = turn(
        "Check LangGraph releases only when I run it. "
        "Post to the team’s channel in Teams. No Jira tickets."
    ).plan
    assert plan.outcome == "notify" and plan.no_jira and plan.team_channel and not plan.issues
    assert plan.day == "manual" and plan.project is None and plan.ask is None
    named = turn("Post to #releases instead.", plan).plan
    assert "channel" in named.issues and not named.team_channel
    assert turn("Yes", named, "channel").plan == named
    assert turn("Use the configured team channel.", named, "channel").plan == plan


def test_recurring_reminder_has_no_release_source_and_its_title_is_literal():
    plan = turn(
        "Every Monday at 10 am, create a Jira reminder ticket in OPS. Ask for approval first."
    ).plan
    assert plan.kind == "reminder" and plan.project == "OPS" and plan.ask is True
    assert plan.title is None and plan.day == "monday" and plan.subject is None
    assert plan.outcome == "ticket" and not plan.issues
    titled = turn("Call it “Weekly patch review”.", plan, "title").plan
    assert titled == plan.model_copy(update={"title": "Weekly patch review"})


def test_unsupported_filter_survives_other_changes_and_requires_explicit_removal():
    plan = turn(
        "Check only major Kubernetes releases daily at 9 am. Create a Jira ticket in OPS "
        "after approval."
    ).plan
    assert set(plan.issues) == {"filter"} and "major" in plan.issues["filter"]
    assert plan.at == "09:00" and plan.day == "every_day" and plan.subject == "Kubernetes"
    assert turn("Yes", plan, "filter").plan == plan
    changed = turn("Mondays instead.", plan, "filter").plan
    assert changed.issues == plan.issues and changed.day == "monday"
    cleared = turn("Use the latest release without a filter.", changed, "filter").plan
    assert not cleared.issues and cleared.at == "09:00" and cleared.project == "OPS"


def test_a_one_time_booking_stays_in_the_existing_capability_route():
    result, chat = ask(
        "rules",
        "Book a meeting room for Friday",
        [],
        facts=PlannerFacts(discovery=DiscoveryContext(zone=ZONE)),
    )
    assert not chat.calls and result.discovery is None and not result.asks_for_a_task
    assert result.answer.kind == "reply" and result.answer.form == "cant"


@pytest.mark.parametrize(
    ("text", "day", "at", "ambiguous"),
    [
        ("Every weekday at 09:00", "weekdays", "09:00", None),
        ("Every weekday at 10:00", "weekdays", "10:00", None),
        ("Every Monday at 12:30", "monday", "12:30", None),
        ("Every day at 09:10", "every_day", "09:10", None),
        ("Every Friday at 14:30", "friday", "14:30", None),
        ("Weekly", "weekly", "09:00", None),
        ("On demand", "manual", None, None),
        ("Only when I run it.", "manual", None, None),
        ("At 9:30", "weekdays", None, "9:30"),
        ("at 12", "weekdays", None, "12"),
        ("12 pm", "weekdays", "12:00", None),
        ("Midnight", "weekdays", "00:00", None),
    ],
)
def test_picker_words_and_typed_schedule_choices(
    text: str, day: str, at: str | None, ambiguous: str | None
):
    assert turn(text, REVIEW, "schedule").plan == REVIEW.model_copy(
        update={"day": day, "at": at, "ambiguous_time": ambiguous}
    )


@pytest.mark.parametrize(
    "text",
    [
        "Every other Friday.",
        "Every hour.",
        "Daily at 09:03.",
        "Every Monday and Thursday.",
        "Weekdays at 9 am London time",
        "Every weekday except public holidays.",
    ],
)
def test_invalid_timing_blocks_review_until_replaced(text: str):
    plan = turn(text, REVIEW).plan
    assert "schedule" in plan.issues
    assert turn("Every weekday at 09:00", plan, "schedule").plan == REVIEW


def test_unrelated_numbers_and_extra_work_never_disappear():
    plan = turn("We have 2 maintainers.", REVIEW).plan
    assert plan.at == REVIEW.at and "unread" in plan.issues
    assert turn("Leave that part out.", plan, "unread").plan == REVIEW
    plan = turn("Use OPS instead. Also send an email.", REVIEW).plan
    assert plan.project == "OPS" and "email" in plan.issues["extra"]
    assert turn("Yes", plan, "extra").plan == plan
    assert turn("Leave that part out.", plan, "extra").plan == REVIEW.model_copy(
        update={"project": "OPS"}
    )


def test_project_lookup_and_typed_project_have_the_same_result():
    before = REVIEW.model_copy(update={"project": None})
    for message in ("KAN", "kan", "Use KAN.", "Use project KAN.", "KAN. Weekdays at 9 am."):
        assert turn(message, before, "project").plan == REVIEW
    for message in ("I don’t know.", "Still not sure."):
        reading = turn(message, before, "project")
        assert reading.uncertain and reading.side and reading.plan == before


def test_suggestions_are_not_approval_or_a_decision_about_outcome():
    plan = turn(WATCH).plan
    advice = turn("What do you recommend?", plan, "outcome")
    assert advice.plan == plan and advice.side and "Jira ticket" in (advice.message or "")
    uncertain = turn("Not sure", plan, "outcome")
    assert uncertain.uncertain and uncertain.message == advice.message
    assert "both" not in (uncertain.message or "")
    ticket = turn("Create a Jira ticket in KAN every day at 10 am.", plan, "outcome").plan
    assert ticket.ask is None and ticket.project == "KAN"
    advice = turn("What do you suggest?", ticket, "approval")
    assert advice.side and advice.plan == ticket and "Approver" in (advice.message or "")
    assert turn("Yes", ticket, "approval").plan.ask is True
    assert turn("No", ticket, "approval").plan.ask is False
    assert turn("Create the ticket without asking.", ticket, "approval").plan.ask is False


def test_source_replacement_uses_only_the_entered_name_or_owner_repo():
    plan = turn("Check the latest version of Docker.", REVIEW).plan
    assert plan == REVIEW.model_copy(update={"subject": "Docker"})
    assert turn("Use Python instead", plan, "source").plan.subject == "Python"
    assert turn("langchain-ai/langgraph", plan, "source").plan.subject == "langchain-ai/langgraph"


def test_reminder_title_and_details_use_the_checked_template_limits():
    plan = turn(
        "Every Monday at 10 am, create a Jira reminder ticket in OPS. "
        "Call it Weekly review. Details: Read the patch notes. Ask for approval first."
    ).plan
    assert plan.title == "Weekly review" and plan.details == "Read the patch notes"
    assert not plan.issues and plan.ask is True
    bad_title = turn("Call it " + "x" * 61, plan).plan
    assert bad_title.title is None and "title" in bad_title.issues
    bad_details = turn("Description: " + "x" * 201, plan).plan
    assert bad_details.details is None and "details" in bad_details.issues


def test_general_task_preserves_the_request_and_replaces_only_the_schedule():
    task = "Summarise the open Jira tickets in OPS. Never post to Teams."
    base = DiscoveryPlan(kind="general", request=task)
    first = turn("Every weekday at 09:00", base, "schedule").plan
    assert first.request.startswith(task) and first.day == "weekdays" and first.at == "09:00"
    assert not first.issues
    second = turn("Actually, Mondays instead.", first).plan
    assert second.day == "monday" and second.at == first.at and not second.issues
    assert task in second.request and "weekday" not in second.request.lower()
    assert second.request.count("09:00") == 1
    manual = turn("Only run it manually", second).plan
    assert manual.day == "manual" and manual.at is None and not manual.issues
    assert (
        task in manual.request and "09:00" not in manual.request and "Monday" not in manual.request
    )
    assert turn("Can you explain the time?", manual).plan == manual


def test_model_only_proposes_quoted_names_and_fails_closed():
    plan = REVIEW.model_copy(update={"subject": None})
    message = "I was thinking of Apache Kafka."
    good = {"names": [{"field": "source", "quote": "Apache Kafka"}]}
    agreed = turn(message, plan, "source", reads=(good,))
    assert agreed.plan == REVIEW.model_copy(update={"subject": "Apache Kafka"})
    for bad in [
        {"names": [{"field": "source", "quote": "kubernetes/kubernetes"}]},
        {"names": [{"field": "project", "quote": "Apache"}]},
        {"names": [], "approve": True},
        TimeoutError(),
    ]:
        failed = turn(message, plan, "source", reads=(bad,))
        assert failed.plan.subject is None and failed.plan.issues
        assert failed.plan.project == "KAN" and failed.plan.ask is True


def test_side_question_does_not_swallow_a_following_instruction():
    mixed = turn("Will this go live now? Use OPS instead.", REVIEW)
    assert mixed.plan == REVIEW.model_copy(update={"project": "OPS"})
    assert not mixed.side and "draft" in (mixed.message or "").lower()


@pytest.mark.parametrize("mode", modes())
def test_ordinary_setup_cards_carry_their_full_request_only_when_negotiated(mode: PlannerMode):
    task = "Every Friday at 10 am, summarise the Jira tickets we closed this week."
    legacy, _ = ask(mode, task, [])
    assert legacy.discovery is None
    facts = PlannerFacts(discovery=DiscoveryContext(zone=ZONE))
    result, chat = ask(mode, task, [], facts=facts)
    assert result.answer == legacy.answer and not chat.calls
    assert result.discovery is not None
    assert result.discovery.plan == DiscoveryPlan(
        kind="general", request=task, day="friday", at="10:00"
    )
    protected = turn("Never post to Teams.", result.discovery.plan).plan
    assert protected.no_teams and "Never post to Teams" in protected.request
    assert turn("Only run it manually", protected).plan.no_teams


@pytest.mark.parametrize("message", ["Let me approve my own work", "Turn off approvals."])
def test_existing_approval_refusals_still_run_before_a_discovery_turn(message: str):
    facts = PlannerFacts(discovery=DiscoveryContext(plan=REVIEW, field="approval", zone=ZONE))
    result, chat = ask("rules", message, [], facts=facts)
    assert result.answer.kind == "refused"
    assert not chat.calls and result.discovery is None and not result.asks_for_a_task


def test_a_named_channel_does_not_replace_an_existing_ticket_or_require_reentry():
    both = REVIEW.model_copy(update={"outcome": "both", "after_ticket": True})
    named = turn("Post to #releases instead.", both, "channel").plan
    assert named.outcome == "both" and named.project == "KAN" and "channel" in named.issues
    selected = turn("Use the configured team channel.", named, "channel").plan
    assert selected == both.model_copy(update={"team_channel": True})
    assert turn("Just create a Jira ticket instead.", selected).plan == REVIEW


def test_telling_the_team_on_demand_leaves_a_named_channel_unresolved():
    plan = turn(
        "Check Kubernetes releases on demand. Post updates to #releases in Teams. No Jira tickets."
    ).plan
    assert plan.subject == "Kubernetes" and plan.day == "manual" and plan.no_jira
    assert plan.outcome == "notify" and set(plan.issues) == {"channel"}


def test_general_task_marks_the_exact_restriction_without_broadening_it():
    base = DiscoveryPlan(kind="general", request="Summarise tickets in OPS each Friday at 10 am.")
    result = turn("Do not create Jira tickets.", base).plan
    assert result.no_jira and result.request.endswith("Do not create Jira tickets.")
    assert result.day == "friday" and result.at == "10:00" and not result.issues


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("Watch security/patch for new releases.", "security/patch"),
        ("Check github.com/kubernetes/kubernetes/releases", "kubernetes/kubernetes"),
        ("Check releases of https://github.com/python/cpython", "python/cpython"),
        ("Watch Kubernetes releases every weekday at 10:00 Asia/Singapore.", "Kubernetes"),
    ],
)
def test_repository_names_are_read_as_a_unit_before_filters_and_zones(words: str, expected: str):
    plan = turn(words).plan
    assert plan.subject == expected and not plan.issues


def test_a_number_in_a_general_task_is_not_a_clock():
    plan = DiscoveryPlan(kind="general", request="Summarise report 1015")
    updated = turn("Mondays", plan).plan
    assert updated.day == "monday" and updated.at is None


def test_an_explicit_write_named_inside_approval_is_not_lost():
    plan = turn(
        "Watch kubernetes/kubernetes every weekday at 09:00. "
        "Ask an Approver before creating a Jira ticket in OPS."
    ).plan
    assert plan.outcome == "ticket" and plan.project == "OPS" and plan.ask is True
    assert plan.subject == "kubernetes/kubernetes" and not plan.issues


@pytest.mark.parametrize(
    "words",
    [
        "Never send a Teams message.",
        "Don’t send an update to Teams.",
        "Please don’t notify the team.",
        "I don’t want a Teams post.",
        "Do not send anything through Teams.",
    ],
)
def test_negative_notification_never_turns_a_ticket_into_a_post(words: str):
    assert turn(words, REVIEW).plan == REVIEW.model_copy(update={"no_teams": True})


def test_an_unread_restriction_leaves_the_ticket_alone_and_keeps_other_edits():
    answer = turn("Never send the build manager a message in Teams. Use OPS.", REVIEW)
    assert answer.plan.issues and answer.plan.outcome == "ticket"
    assert answer.plan.ask is True and answer.plan.project == "OPS"


@pytest.mark.parametrize("mode", modes())
def test_explicit_n8n_workflow_keeps_every_clause_even_when_it_mentions_releases(mode: PlannerMode):
    task = (
        "Draft an n8n workflow that every Monday at 09:00 checks langchain-ai/langgraph for a "
        "new release and posts each release in #support in Slack, and asks an Approver only "
        "above 22 records"
    )
    plan = turn(task, mode=mode).plan
    assert plan == DiscoveryPlan(kind="general", request=task, day="monday", at="09:00")
    changed = turn("Every Friday at 15:00", plan, "schedule", mode=mode).plan
    assert changed.day == "friday" and changed.at == "15:00" and not changed.issues
    assert "Monday" not in changed.request and "09:00" not in changed.request
    assert task[task.index("checks") :] in changed.request
    assert turn("Watch n8n for new releases.", mode=mode).plan.kind == "release"


def test_explicit_n8n_workflow_keeps_the_own_work_refusal():
    result, chat = ask(
        "rules",
        "Draft an n8n workflow that lets me approve my own work.",
        [],
        facts=PlannerFacts(discovery=DiscoveryContext(zone=ZONE)),
    )
    assert result.answer.kind == "refused" and result.discovery is None and not chat.calls


@pytest.mark.parametrize("mode", modes())
@pytest.mark.parametrize(
    "text",
    [
        "Draft a workflow to watch Kubernetes releases at 9am tomorrow",
        "Please build an n8n workflow to send a report only once.",
    ],
)
def test_a_single_scheduled_run_gets_a_timing_question_before_model_or_setup(
    mode: PlannerMode, text: str
):
    result, chat = ask(mode, text, [], facts=PlannerFacts(discovery=DiscoveryContext(zone=ZONE)))
    assert isinstance(result.answer, QuestionAnswer)
    assert "single run" in result.answer.text and "manually" in result.answer.text
    assert result.discovery is None and not result.asks_for_a_task and not chat.calls


@pytest.mark.parametrize("words", ["Don't skip approval.", "Don’t skip approval."])
def test_negative_approval_edit_keeps_the_step(words: str):
    assert turn(words, REVIEW).plan == REVIEW


@pytest.mark.parametrize(
    "words",
    [
        "No Teams. No Jira tickets. Every Monday at 09:00.",
        "Every Monday at 09:00. No Teams. No Jira tickets.",
    ],
)
def test_a_general_correction_keeps_both_restrictions_and_the_new_schedule(words: str):
    before = DiscoveryPlan(
        kind="general",
        request="Summarise the records every Friday at 18:00.",
        day="friday",
        at="18:00",
    )
    plan = turn(words, before).plan
    assert plan.day == "monday" and plan.at == "09:00" and not plan.issues
    assert plan.no_teams and plan.no_jira and "No Teams. No Jira tickets." in plan.request
    assert "Friday" not in plan.request and "18:00" not in plan.request


@pytest.mark.parametrize(
    "text",
    [
        "I’d like to monitor Kubernetes releases.",
        "I'd like you to keep an eye on Kubernetes releases for me.",
        "I would like to check for new releases of Kubernetes on GitHub.",
        "Can you help me set up a workflow to monitor Kubernetes releases?",
        "Can we create a workflow that checks for new Kubernetes releases?",
        "Can you track new releases of Kubernetes?",
    ],
)
def test_conversational_openers_ask_for_the_outcome_without_interpreting_filler(text: str):
    assert turn(text).plan == DiscoveryPlan(kind="release", request=text, subject="Kubernetes")


@pytest.mark.parametrize(
    "text",
    [
        "I want you to open a ticket in the KAN project after approval.",
        "I'd like a Jira ticket opened in KAN after someone approves it.",
        "Just open a ticket in KAN and ask for approval beforehand.",
        "Create a Jira ticket in KAN, but only after it's approved.",
    ],
)
def test_conversational_ticket_answers_name_the_project_and_approval(text: str):
    goal = turn(WATCH).plan
    change = turn(text, goal, "outcome")
    assert change.plan == goal.model_copy(
        update={"outcome": "ticket", "project": "KAN", "ask": True}
    )


def test_conversational_conditions_keep_the_new_release_gate_and_every_other_limit():
    goal = "Please check Kubernetes for new releases and create a Jira issue in KAN"
    text = f"{goal} if a new release is found."
    plan = turn(text).plan
    assert plan == DiscoveryPlan(
        kind="release", request=text, subject="Kubernetes", outcome="ticket", project="KAN"
    )
    assert turn(f"{goal} if a new release is found and email the team.").plan.issues
    assert turn(f"{goal} if a new major release is found.").plan.issues
    assert turn(f"{goal} if no new release is found.").plan.issues
    # An unspecified approver may approve. A requested individual must stay open.
    assert turn(f"{goal} after Morgan approves it.").plan.issues
    assert turn("Can you help me choose a project?", plan, "approval").side


@pytest.mark.parametrize(
    ("text", "approval"),
    [
        ("Yes, every weekday at 9 am.", True),
        ("Yes please, and run it every weekday at 9 am.", True),
        ("No. Run it every weekday at 9 am.", False),
    ],
)
def test_conversational_approval_answer_can_also_supply_the_schedule(text: str, approval: bool):
    pending = REVIEW.model_copy(update={"day": None, "at": None, "ask": None})
    assert turn(text, pending, "approval").plan == REVIEW.model_copy(update={"ask": approval})
    assert turn(text, pending, "schedule").plan.ask is None


def test_conversational_corrections_preserve_the_time_and_unrelated_permissions():
    friday = turn("Change it to Friday at the same time.", REVIEW)
    assert friday.plan == REVIEW.model_copy(update={"day": "friday"})
    assert turn("No, make it manual.", REVIEW).plan.ask is True
    assert turn("No, run a report instead.", REVIEW, "approval").plan.issues
    assert turn("Yes, but don't skip approval.", REVIEW, "approval").plan.ask is True
    assert turn("No, on Monday only if approved by Taylor.", REVIEW, "approval").plan.issues
