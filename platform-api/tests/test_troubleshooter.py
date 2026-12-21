import re
from datetime import datetime
from typing import get_args

import pytest

from platform_api.monitoring.events import RunFailedData
from platform_api.monitoring.troubleshooter import (
    ADVICE,
    MISSING_START,
    SAFETY_STOPS,
    TEST_RUN_STOPS,
    CannotRetry,
    CanRetry,
    answers,
    asks_the_model,
    explain,
    explain_failure,
    what_happened,
)
from platform_api.shared import (
    CANNOT_SEAL,
    DRAFT_CHANGED,
    FINISHED_WITHOUT_THE_CHANGE,
    GONE_FROM_N8N,
    JIRA_SITE_CHANGED,
    JIRA_SITE_CHANGED_UNASKED,
    NO_START_BLOCK,
    OLD_CANNOT_SEAL,
    TEAM_TIME_ZONE,
    UNKNOWN_PUBLISHER_WORDS,
    WRITE_STOP_ADVICE,
    would_run_for_real,
)
from platform_api.wire import FailureReason, FailureStage


def test_every_failure_reason_has_advice():
    assert set(ADVICE) == set(get_args(FailureReason.__value__))


def failure(
    reason: FailureReason, retryable: bool, stage: FailureStage = "working", message: str = "m"
) -> RunFailedData:
    return RunFailedData(stage=stage, reason=reason, retryable=retryable, message=message)


def test_a_retryable_agent_error_gets_the_generic_advice():
    assert explain_failure(failure("AgentError", True)) == explain("AgentError")


def test_a_refused_write_is_told_to_check_jira_before_any_new_run():
    assert explain_failure(failure("WriteFailed", True)) == explain("WriteFailed")
    advice = explain_failure(failure("WriteFailed", False))
    assert advice != explain("WriteFailed")
    assert advice.suggested_action == "ask_maintainer"
    assert "refused the write" in advice.likely_cause
    assert "can’t prove it made" in advice.likely_cause
    assert WRITE_STOP_ADVICE in advice.suggestion


def test_no_advice_uses_the_word_key_for_the_label_a_person_looks_for():
    stops = [
        failure(reason, retryable)
        for reason in get_args(FailureReason.__value__)
        for retryable in (True, False)
    ]
    for stop in stops:
        said = " ".join(
            [explain_failure(stop).likely_cause, explain_failure(stop).suggestion]
        ).lower()
        assert "write key" not in said


def test_other_reasons_ignore_the_retryable_flag():
    for reason in get_args(FailureReason.__value__):
        if reason in {"AgentError", "WriteFailed"}:
            continue
        assert explain_failure(failure(reason, False)) == explain(reason)
        assert explain_failure(failure(reason, True)) == explain(reason)


AGENTS_STOPPED = "The agents couldn’t finish this step."

# Each stop as the platform writes it (orchestration's service.py and runs.py), with what the
# person is told happened. That answer may hold only what the stop itself carries.
LIVE_CHECK_STOPPED = (
    "The live check stopped this try before any step ran, so it read and changed nothing."
)

STOPS: list[tuple[FailureStage, FailureReason, bool, str, str]] = [
    (
        "working",
        "AgentError",
        True,
        "UpstreamUnavailable: Could not check LangGraph: GitHub had a problem three times in a row",
        "GitHub didn’t answer.",
    ),
    (
        "working",
        "AgentError",
        True,
        "ModelUnavailable: The model did not answer in time. Try again, or pick a faster model.",
        "An agent could not finish its work.",
    ),
    (
        "working",
        "AgentError",
        False,
        "ModelNeeded: Connect an AI model in Settings to run agents.",
        "No AI model is connected, so the agents couldn’t start.",
    ),
    (
        "working",
        "AgentError",
        False,
        "AgentTooSlow: Release reader ran out of time. A task has 50 seconds.",
        "An agent ran out of time before it finished.",
    ),
    (
        "working",
        "AgentError",
        False,
        "AgentTooLong: Release reader used all 8 steps without finishing.",
        "An agent used all its steps without finishing.",
    ),
    (
        "working",
        "AgentError",
        False,
        "UpstreamRejected: GitHub answered 404 Not Found",
        AGENTS_STOPPED,
    ),
    (
        "working",
        "AgentError",
        False,
        "UpstreamRejected: Could not check LangGraph: No release has a plain version number",
        AGENTS_STOPPED,
    ),
    (
        "working",
        "AgentError",
        False,
        "AgentError: The Version checker stopped because of an unexpected error",
        AGENTS_STOPPED,
    ),
    (
        "working",
        "AgentError",
        False,
        "The agent runtime refused the task (422): bad inputs",
        AGENTS_STOPPED,
    ),
    (
        "working",
        "AgentError",
        False,
        'The agents titled the ticket for LangGraph differently from "Upgrade LangGraph from '
        '1.2.14 to 1.2.16"',
        AGENTS_STOPPED,
    ),
    (
        "working",
        "UnboundIntent",
        False,
        "No connector is bound for create_ticket",
        "The agents proposed an action this workflow cannot carry out.",
    ),
    (
        "pending",
        "DispatchFailed",
        True,
        "The workflow engine did not take the work leg: n8n is down",
        "The platform could not hand the run to the workflow engine.",
    ),
    (
        "working",
        "TimedOut",
        True,
        "The workflow engine did not come back while the run was working",
        "The run waited too long for the workflow engine and gave up.",
    ),
    (
        "proposed",
        "WorkflowNodeError",
        True,
        "The n8n workflow 'release-check' failed at its step 'Ask approval': boom",
        "A step in the workflow engine failed.",
    ),
    (
        "proposed",
        "OutOfOrderStep",
        False,
        "The workflow called write_action out of order. Reload it from git and start a new run",
        "The workflow called a step out of order, so the run stopped.",
    ),
    (
        "acting",
        "WriteUnconfirmed",
        True,
        "0 confirmed, 1 unconfirmed, 0 not tried.",
        "Jira may already have created the ticket.",
    ),
    (
        "acting",
        "WriteFailed",
        True,
        "jira create_ticket failed: read timed out",
        "The approved write action could not be completed.",
    ),
    (
        "acting",
        "WriteFailed",
        False,
        "jira create_ticket was refused: Jira answered 400 Bad Request",
        "The approved write was refused.",
    ),
    (
        "acting",
        "WriteFailed",
        False,
        "jira create_ticket was refused: Jira already has MOCK-1 with this run’s label, but "
        "the platform did not make it. A person needs to check that ticket.",
        "The approved write was refused.",
    ),
    (
        "acting",
        "SafetyDenied",
        False,
        "the safety checker denied the write: digest_mismatch",
        "The safety checker blocked the write action.",
    ),
    (
        "acting",
        "TimedOut",
        True,
        "The workflow engine did not come back while the run was acting",
        "The run waited too long for the workflow engine and gave up.",
    ),
    (
        "acting",
        "DispatchFailed",
        True,
        "The workflow engine did not take the act leg: n8n is down",
        "The platform could not hand the run to the workflow engine.",
    ),
    (
        "acting",
        "WorkflowNodeError",
        True,
        "The n8n workflow 'release-check' failed at its step 'Write action': boom",
        "A step in the workflow engine failed.",
    ),
    (
        "acting",
        "StoppedByUpdate",
        False,
        "This run started before the update and may have partly finished. Check Jira before you "
        "start it again.",
        "The platform was updated while this run was on the old shared workflow, which the "
        "update removed, so the run could not carry on.",
    ),
    (
        "pending",
        "SafetyDenied",
        False,
        "This version failed the check.",
        "The run stopped as it started, because this version of the workflow hasn’t passed the "
        "safety check.",
    ),
    (
        "pending",
        "SafetyDenied",
        False,
        "Published by someone we don’t know.",
        "The run stopped as it started, because the platform can’t tell who published this "
        "version of the workflow.",
    ),
    (
        "working",
        "SafetyDenied",
        False,
        "This workflow was deleted. Nothing was written.",
        "The run stopped before it asked for approval, because the workflow was deleted.",
    ),
    (
        "working",
        "SafetyDenied",
        False,
        "The platform isn’t fully set up, so it can’t ask an Approver.",
        "The run stopped before it asked for approval, because the platform isn’t fully set up.",
    ),
    (
        "working",
        "LiveCheck",
        True,
        "Jira project MOCK now needs Component/s on new tickets.",
        LIVE_CHECK_STOPPED,
    ),
    (
        "pending",
        "LiveCheck",
        True,
        "Jira didn’t answer, so nothing ran.",
        LIVE_CHECK_STOPPED,
    ),
    (
        "acting",
        "LiveCheck",
        True,
        "Jira refused the key. An Admin checks it on Settings, Systems.",
        LIVE_CHECK_STOPPED,
    ),
]

SAFETY_STOPS_BEFORE_A_WRITE = [
    row for row in STOPS if row[1] == "SafetyDenied" and row[0] != "acting"
]


def stopped(row: tuple[FailureStage, FailureReason, bool, str, str]) -> RunFailedData:
    stage, reason, retryable, message, _ = row
    return failure(reason, retryable, stage, message)


def test_the_stops_cover_every_failure_reason():
    assert {reason for _, reason, *_ in STOPS} == set(get_args(FailureReason.__value__))


@pytest.mark.parametrize("row", STOPS, ids=lambda row: f"{row[0]}-{row[3][:30]}")
def test_what_happened_says_only_what_the_stop_carries(
    row: tuple[FailureStage, FailureReason, bool, str, str],
):
    assert answers(stopped(row)).what_happened == row[4]


RETIRED_NAMES = ("use case", "template", "room lead", "release checker")


def test_no_stop_sentence_uses_a_retired_name():
    """The row, the banner, Recent runs and the Software page show this sentence as the server
    writes it, so it uses the names in GLOSSARY.md itself."""
    said = [what_happened(stopped(row)) for row in STOPS] + [
        what_happened(failure(reason, retryable, stage))
        for reason in get_args(FailureReason.__value__)
        for retryable in (True, False)
        for stage in get_args(FailureStage.__value__)
    ]
    for sentence in said:
        for name in RETIRED_NAMES:
            assert name not in sentence.lower(), sentence


def test_what_happened_is_the_advice_explanation_unless_github_didnt_answer():
    for row in STOPS:
        if "GitHub had a problem" not in row[3]:
            assert answers(stopped(row)).what_happened == explain_failure(stopped(row)).explanation


@pytest.mark.parametrize(
    "said",
    [
        "Could not check LangGraph: GitHub had a problem three times in a row",
        "Could not check LangGraph: GitHub returned 503 Service Unavailable three times",
        "None of the 3 watched software could be checked. GitHub could not be reached three times",
    ],
)
def test_github_not_answering_is_one_sentence_with_the_time_it_stopped(said: str):
    stop = failure("AgentError", True, message=f"UpstreamUnavailable: {said}")
    at = datetime(2026, 11, 13, 8, 0, 31, tzinfo=TEAM_TIME_ZONE)
    assert answers(stop, at).what_happened == "GitHub didn’t answer at 8:00."


@pytest.mark.parametrize(
    "said",
    [
        "UpstreamRejected: GitHub answered 404 Not Found",
        "UpstreamRejected: GitHub couldn’t find that repository, or its key can’t see it",
        "UpstreamRejected: GitHub refused the read. Check GitHub’s key on Settings, Systems",
    ],
)
def test_a_github_refusal_is_not_github_not_answering(said: str):
    stop = failure("AgentError", False, message=said)
    assert "GitHub" not in answers(stop).what_happened


def test_an_agent_stop_with_no_known_reason_gets_one_advice_naming_no_cause():
    first, *others = [explain_failure(stopped(row)) for row in STOPS if row[4] == AGENTS_STOPPED]
    assert len(others) == 4 and all(advice == first for advice in others)
    assert first.suggested_action == "ask_maintainer"
    assert "new run" in first.suggestion
    assert "whoever runs the platform" in first.suggestion, "an Admin can't fix each of them"


def test_a_stop_for_a_missing_setting_never_names_the_setting_to_a_person():
    advice = explain_failure(failure("SafetyDenied", False, message=CANNOT_SEAL))
    for said in (CANNOT_SEAL, advice.explanation, advice.likely_cause, advice.suggestion):
        assert "SETTINGS_ENCRYPTION_KEY" not in said and "resume address" not in said


def test_no_model_connected_is_told_to_connect_one():
    advice = explain_failure(
        failure("AgentError", False, message="ModelNeeded: Connect an AI model in Settings.")
    )
    assert "connect an AI model in Settings" in advice.suggestion


def test_nothing_was_written_before_the_write_step_whatever_the_workflow_writes():
    for row in STOPS:
        if row[0] != "acting":
            assert answers(stopped(row)).what_affected == "Nothing was written."


@pytest.mark.parametrize("row", SAFETY_STOPS_BEFORE_A_WRITE, ids=lambda row: row[3][:30])
def test_a_safety_stop_before_any_write_says_nothing_of_a_blocked_write_or_of_jira(
    row: tuple[FailureStage, FailureReason, bool, str, str],
):
    stop = stopped(row)
    advice, got = explain_failure(stop), answers(stop)
    said = " ".join(
        [
            advice.explanation,
            advice.likely_cause,
            advice.suggestion,
            got.what_affected,
            got.safe_to_retry,
        ]
    )
    assert "blocked the write" not in said
    assert "Jira" not in said and "ticket" not in said
    assert advice.suggested_action == "ask_maintainer" and not got.retry.possible


def test_each_safety_stop_before_any_write_has_its_own_advice():
    advice = [explain_failure(stopped(row)) for row in SAFETY_STOPS_BEFORE_A_WRITE]
    assert len({a.explanation for a in advice}) == len(advice)
    assert explain("SafetyDenied") not in advice


def test_at_the_write_step_a_write_may_have_reached_jira_and_no_answer_says_start_a_new_run():
    for row in STOPS:
        if row[0] != "acting":
            continue
        got = answers(stopped(row))
        assert got.what_affected == "The approved write may or may not have reached Jira."
        said = " ".join([got.what_happened, got.what_affected]).lower()
        assert "nothing was written" not in said
        assert "new run" not in said
        if got.retry.possible:
            assert "nothing was written" not in got.safe_to_retry.lower()
            assert "new run" not in got.safe_to_retry.lower()
        else:
            assert WRITE_STOP_ADVICE in got.safe_to_retry


def test_the_two_refused_cases_cannot_be_retried_and_go_to_support():
    for stop in (failure("AgentError", False), failure("WriteFailed", False, "acting")):
        got = answers(stop)
        assert got.retry.possible is False and got.retry.asks_again is False
        assert got.next == "report"
        assert got.safe_to_retry.startswith("No. This kind of stop can’t be retried. ")
        assert explain_failure(stop).suggestion in got.safe_to_retry


def test_safe_to_retry_starts_with_a_verdict_or_a_check_for_uncertain_writes():
    for row in STOPS:
        got = answers(stopped(row))
        if row[1] == "WriteUnconfirmed":
            assert got.safe_to_retry.startswith("Check first.")
        else:
            assert got.safe_to_retry.startswith("Yes. " if row[2] else "No. ")


def test_a_stop_that_cannot_be_retried_says_what_to_do_instead():
    for row in STOPS:
        if not row[2]:
            assert explain_failure(stopped(row)).suggestion in answers(stopped(row)).safe_to_retry


def test_a_retry_says_to_wait_or_check_first_when_retrying_at_once_would_fail_again():
    limited = failure(
        "AgentError",
        True,
        message="UpstreamUnavailable: GitHub is limiting how often we can ask.",
    )
    assert "Wait a few minutes first." in answers(limited).safe_to_retry
    down = answers(failure("DispatchFailed", True))
    assert "Check that the workflow engine is running first" in down.safe_to_retry
    plain = answers(failure("AgentError", True)).safe_to_retry
    assert "first" not in plain


def test_a_retry_is_possible_exactly_when_the_failure_is_retryable():
    for row in STOPS:
        got = answers(stopped(row))
        assert got.retry.possible is row[2]
        assert got.next == ("retry" if row[2] else "report")


def test_a_retry_before_the_write_runs_the_work_again_and_waits_for_a_yes():
    for row in STOPS:
        if row[0] == "acting" or not row[2]:
            continue
        got = answers(stopped(row))
        assert got.retry.asks_again is True
        assert got.safe_to_retry.endswith("Nothing was written, so a retry is safe.")


@pytest.mark.parametrize(
    "reason", ["WriteFailed", "TimedOut", "DispatchFailed", "WorkflowNodeError"]
)
def test_a_retry_at_the_write_step_carries_on_without_a_new_yes(reason: FailureReason):
    got = answers(failure(reason, True, "acting"))
    assert (got.retry.possible, got.retry.asks_again) == (True, False)
    assert got.next == "retry"
    assert "nobody has to approve again" in got.safe_to_retry


def test_jira_not_connected_is_told_to_connect_it_in_settings():
    advice = explain_failure(
        failure("AgentError", False, message="JiraNotConnected: Jira is not connected.")
    )
    assert advice != explain_failure(failure("AgentError", False))
    assert "connect Jira in Settings" in advice.suggestion


def test_a_refused_jira_is_told_to_check_the_connection_and_not_to_retry():
    advice = explain_failure(
        failure("AgentError", False, message="JiraRefused: Jira refused the request.")
    )
    assert advice != explain_failure(failure("AgentError", False))
    assert "check the Jira connection in Settings" in advice.suggestion


def test_the_generic_agent_error_names_no_service():
    said = explain("AgentError").likely_cause
    assert "GitHub" not in said and "Jira" not in said


def test_a_rate_limited_stop_is_told_to_wait_before_retrying():
    message = (
        "UpstreamUnavailable: Could not check LangGraph: GitHub is limiting how often we "
        "can ask it. Try again later"
    )
    advice = explain_failure(failure("AgentError", True, message=message))
    assert advice.suggested_action == "retry"
    assert advice.suggestion.startswith("Wait")
    assert "GitHub" not in advice.likely_cause
    other = explain_failure(failure("AgentError", True, message="UpstreamUnavailable: down"))
    assert other == explain("AgentError")


def test_a_model_that_refused_the_call_is_named_and_a_retry_is_never_promised():
    message = "ModelRefused: The provider refused the call: your credit or quota is used up."
    stop = failure("AgentError", True, message=message)
    advice = explain_failure(stop)
    assert advice.explanation == "The AI model refused the call, so the agents couldn’t finish."
    assert advice.suggestion == "Ask an Admin to check Settings, AI model."
    said = answers(stop)
    assert said.what_happened == advice.explanation
    assert said.safe_to_retry.startswith(
        "Yes. Wait until the AI model works again. A retry before then is refused the same way. "
    )
    assert said.safe_to_retry.endswith("Nothing was written, so a retry is safe.")
    assert (said.retry.possible, said.next) == (True, "retry")
    # The same stop from a task that can't be retried is told the same, with no retry.
    assert explain_failure(failure("AgentError", False, message=message)) == advice


def test_a_workflow_with_no_start_from_the_portal_is_named_and_not_safe_to_retry():
    stop = failure(
        "DispatchFailed", False, "pending", f"n8n did not take the start: {NO_START_BLOCK}"
    )
    advice = explain_failure(stop)
    assert "Start from the Portal" in advice.explanation
    assert "workflow engine" not in f"{advice.likely_cause} {advice.suggestion}"
    said = answers(stop)
    assert said.what_happened == advice.explanation
    assert said.safe_to_retry == f"No. This kind of stop can’t be retried. {advice.suggestion}"
    assert (said.retry.possible, said.next) == (False, "report")


def test_a_test_run_whose_draft_changed_in_n8n_says_so_and_offers_a_new_test_run():
    """Walk 4, major 3: the run page blamed the workflow engine and offered a Retry that ran the
    same check again and failed the same way."""
    stop = failure(
        "DispatchFailed", False, "pending", f"n8n did not take the start: {DRAFT_CHANGED}"
    )
    advice = explain_failure(stop)
    said = answers(stop)
    assert said.what_happened == (
        "The check didn’t start, because the workflow changed in n8n after the platform checked it."
    )
    assert "workflow engine" not in f"{advice.likely_cause} {advice.suggestion}"
    assert (said.retry.possible, said.next) == (False, "test_again")
    assert "Do a check again" in said.safe_to_retry


def test_a_test_run_with_a_block_that_would_run_for_real_offers_to_change_it():
    words = would_run_for_real(["Shape releases"])
    stop = failure("DispatchFailed", False, "pending", f"n8n did not take the start: {words}")
    said = answers(stop)
    assert said.what_happened == "The check didn’t start, because a block in it would run for real."
    assert (said.retry.possible, said.next) == (False, "change")
    assert "workflow engine" not in said.safe_to_retry


def test_a_run_whose_execution_finished_without_the_change_says_so_and_guesses_nothing():
    """Walk 4, minor 4: the troubleshooter guessed at a run n8n had finished long before."""
    stop = failure("WorkflowNodeError", False, "acting", FINISHED_WITHOUT_THE_CHANGE)
    said = answers(stop)
    assert said.what_happened == FINISHED_WITHOUT_THE_CHANGE
    assert said.what_affected == "The approved change wasn’t made."
    assert (said.retry.possible, said.next) == (False, "change")
    assert "Yes exit" in explain_failure(stop).likely_cause
    assert not asks_the_model(stop)


def test_only_an_engine_that_did_not_answer_is_blamed_on_the_engine():
    said = answers(failure("DispatchFailed", True, "pending", "n8n did not take the start: 503"))
    assert said.what_happened == "The platform could not hand the run to the workflow engine."
    assert said.next == "retry"


NO_START = failure(
    "DispatchFailed", False, "pending", f"n8n did not take the start: {NO_START_BLOCK}"
)
EVERY_STOP = [stopped(row) for row in STOPS] + [NO_START]


def test_no_stop_sends_anyone_to_someone_with_n8n_access():
    """Walk 8, S2b-03 and W10e: nobody has an account in the platform's n8n (ADR 0058), so no
    suggestion asks for someone with n8n access or sends a reader to look in n8n."""
    for stop in EVERY_STOP:
        said = f"{explain_failure(stop).suggestion} {answers(stop).safe_to_retry}"
        assert "n8n access" not in said, said
        assert "Ask someone" not in said, said


def test_a_stop_the_workflow_cannot_explain_names_the_step_that_works():
    where = {
        UNKNOWN_PUBLISHER_WORDS: (
            "Nothing was read or written. Put back the approved version, or change it with Open "
            "in n8n, then run it again. If neither works, report it to support."
        ),
        GONE_FROM_N8N: (
            "Nothing was read or written. This workflow is gone from n8n, so it can’t run. Its "
            "runs and versions are kept. If that was a mistake, report it to support."
        ),
    }
    assert SAFETY_STOPS[UNKNOWN_PUBLISHER_WORDS].suggestion == where[UNKNOWN_PUBLISHER_WORDS]
    assert TEST_RUN_STOPS[GONE_FROM_N8N].suggestion == where[GONE_FROM_N8N]
    assert MISSING_START.suggestion == (
        "Add Start from the Portal with Open in n8n, then run it again. If you can’t, "
        "report it to support."
    )


def test_a_version_that_failed_the_check_is_changed_through_a_sandbox_copy():
    """Walk 8, S2b-03: nobody has an account in the platform's n8n, so no one is sent to look
    there. The step that works is the sandbox copy, for everyone who reads it."""
    stop = failure("SafetyDenied", False, "pending", "This version failed the check.")
    want = (
        "No. This kind of stop can’t be retried. Nothing was read or written. Change this "
        "version with Open in n8n, then start a new run once it passes the check. If that "
        "can’t be done, report it to support."
    )
    assert answers(stop).safe_to_retry == want


NAMED = ("“Slack post”", "“Jira create”")


def test_a_retry_from_the_first_step_names_n8n_s_blocks_that_ran_and_runs_them_again():
    """Walk 5: "Nothing was written, so a retry is safe" was said after n8n's own blocks that
    change or send something had run, and a retry from the first step runs them again."""
    ran = ("Slack post", "Jira create")
    said = answers(failure("WorkflowNodeError", True), check=CanRetry(True, ran, ran))
    assert (said.retry.possible, said.next) == (True, "retry")
    assert not said.safe_to_retry.startswith("Yes")
    assert "safe" not in said.safe_to_retry
    assert "again" in said.safe_to_retry
    for name in NAMED:
        assert name in said.safe_to_retry and name in said.what_affected
    assert "Nothing was written" not in said.what_affected


def test_a_retry_that_keeps_n8n_s_blocks_as_they_ran_says_they_don_t_run_again():
    said = answers(failure("WorkflowNodeError", True), check=CanRetry(False, ("Slack post",)))
    assert said.safe_to_retry.startswith("Yes. ")
    assert NAMED[0] in said.safe_to_retry and NAMED[0] in said.what_affected
    assert "Nothing was written" not in said.what_affected


def test_a_retry_after_none_of_n8n_s_blocks_that_change_things_ran_is_safe():
    said = answers(failure("WorkflowNodeError", True), check=CanRetry(True))
    assert said.safe_to_retry == "Yes. Nothing was written, so a retry is safe."
    assert said.what_affected == "Nothing was written."


def test_a_retry_at_the_write_says_it_finds_an_earlier_ticket_only_where_our_write_runs_again():
    """Our write is keyed, so a retry of it never makes a second ticket. A retry that runs one of
    n8n's own blocks again at the write step, or carries on anywhere else, can say no such
    thing (the walk 5 review, minor 3)."""
    stop = failure("WorkflowNodeError", True, "acting")
    ours = answers(stop, check=CanRetry(False, ("Slack post",), at_our_write=True))
    assert "It checks for an unconfirmed ticket" in ours.safe_to_retry
    elsewhere = answers(stop, check=CanRetry(False, ("Slack post",)))
    assert elsewhere.safe_to_retry.startswith("Yes. ") and "ticket" not in elsewhere.safe_to_retry
    theirs = answers(stop, check=CanRetry(False, ("Slack post",), ("Slack post",)))
    assert "ticket" not in theirs.safe_to_retry
    assert theirs.safe_to_retry.startswith("Check first.")
    assert NAMED[0] in theirs.safe_to_retry and NAMED[0] in theirs.what_affected
    assert (theirs.retry.possible, theirs.retry.asks_again) == (True, False)


def test_a_retry_nobody_can_tell_what_ran_before_never_says_nothing_was_written():
    """Walk 5 review, M1 and minor 2: n8n holds no record of what ran, so neither answer may say
    nothing was written or that a retry is safe."""
    stop = failure("WorkflowNodeError", True)
    for check in (CanRetry(True, None, None), CanRetry(False, None, None)):
        said = answers(stop, check=check)
        assert said.safe_to_retry.startswith("Check first. "), check
        assert "Nothing was written" not in said.safe_to_retry + said.what_affected, check
        assert said.retry.possible
    kept = answers(stop, check=CanRetry(False, None, ()))
    assert kept.safe_to_retry.startswith("Yes. ") and "no step before it" in kept.safe_to_retry
    assert "Nothing was written" not in kept.safe_to_retry + kept.what_affected


def test_a_retry_n8n_can_t_say_where_it_carries_on_names_what_may_run_again():
    said = answers(
        failure("WorkflowNodeError", True, "acting"), check=CanRetry(False, ("Slack post",), None)
    )
    assert said.safe_to_retry.startswith("Check first. ") and NAMED[0] in said.safe_to_retry
    assert "ticket" not in said.safe_to_retry


def test_n8n_s_retry_after_an_earlier_try_of_the_run_says_check_first():
    """W7c review, minor 1: n8n's retry carries on the newest try, and n8n's own block that an
    earlier try ran, which the newest didn't, may run again. Where the newest's own answer is
    Check first already, both reasons are said."""
    stop = failure("WorkflowNodeError", True, "acting")
    ours = answers(
        stop, check=CanRetry(False, ("Slack post",), at_our_write=True, earlier=("Slack post",))
    )
    assert ours.safe_to_retry == (
        "Check first. “Slack post” ran in an earlier try of this run, and a retry may run it again."
    )
    assert NAMED[0] in ours.what_affected
    unknown = answers(stop, check=CanRetry(False, None, at_our_write=True, earlier=None))
    assert unknown.safe_to_retry == (
        "Check first. The platform can’t tell which steps an earlier try of this run ran. A step "
        "that changes or sends something may run again."
    )
    carried = answers(
        stop,
        check=CanRetry(
            False, ("Top stories", "Slack post"), ("Top stories",), earlier=("Slack post",)
        ),
    )
    assert carried.safe_to_retry == (
        "Check first. A retry carries on at “Top stories”, so it runs again, and it may have done "
        "its part before the run stopped. “Slack post” ran in an earlier try of this run, and a "
        "retry may run it again."
    )
    assert (carried.retry.possible, carried.retry.asks_again) == (True, False)


@pytest.mark.parametrize("words", [UNKNOWN_PUBLISHER_WORDS, OLD_CANNOT_SEAL, JIRA_SITE_CHANGED])
def test_a_safety_stop_stored_before_the_words_turned_curly_gets_the_same_advice(words: str):
    """A run stopped before 4 Dec 2026 holds the platform's words with a straight apostrophe."""
    now = failure("SafetyDenied", False, "pending", words)
    before = failure("SafetyDenied", False, "pending", words.replace("’", "'"))
    assert before.message != now.message
    assert (
        explain_failure(before)
        == explain_failure(now)
        != explain_failure(failure("SafetyDenied", False, "pending", "m"))
    )


def block_stop(block: str | None, own_error: str | None = None) -> RunFailedData:
    return RunFailedData.model_validate(
        {
            "stage": "working",
            "reason": "WorkflowNodeError",
            "retryable": True,
            "message": f"“{block}” failed in n8n: m.",
            "block": block,
            "own_error": own_error,
        }
    )


def test_a_block_stop_s_details_name_the_block_and_where_n8n_says_the_error_is():
    """Walk 7: every block stop read "A workflow node could not reach the platform, or the
    workflow was changed in a way that breaks it.", a guess that was untrue for a broken block.
    The model is still asked for the cause of each."""
    setting = block_stop("Set fields", "setting")
    assert explain_failure(setting).likely_cause == (
        "n8n stopped the run at “Set fields”, on an error in one of the block’s settings."
    )
    other = block_stop("HTTP Request")
    assert explain_failure(other).likely_cause == (
        "n8n stopped the run at “HTTP Request”. The failure text says what n8n reported."
    )
    # W16h B2: the headline names the block, not the engine.
    assert explain_failure(other).explanation == "“HTTP Request” failed."
    unnamed = block_stop(None)
    assert explain_failure(unnamed) == explain("WorkflowNodeError")
    assert all(asks_the_model(stop) for stop in (setting, other, unnamed))


def test_affected_never_says_the_block_the_run_stopped_at_ran_before_it_stopped():
    """Walk 7 (S2-14, S3-07): "“Code in JavaScript” ran before the run stopped." named the block
    the run stopped at. n8n's own block that stopped may have done part of its work first."""
    code = block_stop("Code in JavaScript", "code")
    alone = answers(code, check=CanRetry(True, ("Code in JavaScript",), ("Code in JavaScript",)))
    assert alone.what_affected == (
        "The run stopped at “Code in JavaScript”, which may have done part of its work first."
    )
    http = block_stop("HTTP Request")
    ran = ("Post releases in Teams", "HTTP Request")
    both = answers(http, check=CanRetry(True, ran, ran))
    assert both.what_affected == (
        "“Post releases in Teams” ran before the run stopped. The run stopped at “HTTP Request”, "
        "which may have done part of its work first."
    )


# A run at or under its Ask an Approver step's number: nobody was asked (ADR 0070, section 5).

UNDER_ITS_NUMBER = [
    failure(reason, retryable, "acting", message).model_copy(update={"nobody_asked": True})
    for reason in get_args(FailureReason.__value__)
    for retryable in (True, False)
    for message in ("m", JIRA_SITE_CHANGED, JIRA_SITE_CHANGED_UNASKED, FINISHED_WITHOUT_THE_CHANGE)
]
CHECKS = [
    None,
    CanRetry(False, at_our_write=True),
    CanRetry(False),
    CannotRetry(f"n8n no longer has the run. {WRITE_STOP_ADVICE}"),
]
AN_APPROVAL = re.compile(r"(?i)approv(?!er step)")


def every_word(stop: RunFailedData, check: CanRetry | CannotRetry | None) -> str:
    said = answers(stop, check=check)
    advice = explain_failure(stop, check)
    return " ".join(
        (
            advice.explanation,
            advice.likely_cause,
            advice.suggestion,
            said.what_happened,
            said.what_affected,
            said.safe_to_retry,
        )
    )


@pytest.mark.parametrize("stop", UNDER_ITS_NUMBER, ids=lambda f: f"{f.reason}-{f.retryable}")
@pytest.mark.parametrize("check", CHECKS, ids=["alone", "our-write", "after-the-step", "no-retry"])
def test_a_run_nobody_was_asked_about_never_hears_of_an_approval(
    stop: RunFailedData, check: CanRetry | CannotRetry | None
):
    assert AN_APPROVAL.search(every_word(stop, check)) is None, every_word(stop, check)


def test_a_retry_of_a_run_nobody_was_asked_about_says_nobody_is_asked():
    stop = failure("WriteFailed", True, "acting").model_copy(update={"nobody_asked": True})

    assert explain_failure(stop).suggestion == (
        "Retry the run. It carries on after the Ask an Approver step, so nobody is asked."
    )
    assert answers(stop, check=CanRetry(False, at_our_write=True)).safe_to_retry == (
        "Yes. A retry checks the step’s count again, so nobody is asked. "
        "It checks for an unconfirmed ticket before continuing."
    )
    assert answers(stop, check=CanRetry(False)).safe_to_retry == (
        "Yes. A retry carries on from the step that stopped, after the Ask an Approver step, so "
        "nobody is asked."
    )
    assert answers(stop).what_affected == "The write may or may not have reached Jira."
    ended = failure("WorkflowNodeError", False, "acting", FINISHED_WITHOUT_THE_CHANGE)
    never_made = ended.model_copy(update={"nobody_asked": True})
    assert answers(never_made).what_affected == "The change wasn’t made."
    assert answers(ended).what_affected == "The approved change wasn’t made."


def test_a_run_an_approver_approved_reads_word_for_word_as_before():
    stop = failure("WriteFailed", True, "acting")
    again = "Retry the run. It carries on after the approval, so nobody has to approve again."

    assert explain_failure(stop).explanation == (
        "The approved write action could not be completed."
    )
    assert explain_failure(stop).suggestion == again
    assert explain_failure(failure("WriteFailed", False, "acting")).explanation == (
        "The approved write was refused."
    )
    moved = explain_failure(failure("SafetyDenied", False, "acting", JIRA_SITE_CHANGED))
    assert moved.likely_cause == (
        "The platform now uses another Jira than the one the Approvers approved, so the safety "
        "checker stopped the write."
    )
    assert answers(stop).what_affected == "The approved write may or may not have reached Jira."
    assert answers(stop, check=CanRetry(False, at_our_write=True)).safe_to_retry == (
        "Yes. A retry checks the approval, so nobody has to approve again. "
        "It checks for an unconfirmed ticket before continuing."
    )
    assert answers(stop, check=CanRetry(False)).safe_to_retry == (
        "Yes. A retry carries on from the step that stopped, after the approval, so nobody has "
        "to approve again."
    )


def test_unconfirmed_write_explains_recovery_without_promising_another_create():
    stop = failure("WriteUnconfirmed", True, "acting")
    said = answers(stop, check=CanRetry(False, at_our_write=True))
    assert said.retry.possible and not said.retry.asks_again
    assert said.safe_to_retry.startswith("Check first.")
    assert "only if it can verify" in said.safe_to_retry
    assert "Stay on this run" in said.safe_to_retry
    assert not answers(stop, check=CannotRetry("The workflow changed.")).retry.possible
