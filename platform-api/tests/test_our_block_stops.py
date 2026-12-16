"""A stop at one of our own blocks is told in our platform's words (W16c, 5 Dec). Our blocks call
only our platform, which refuses in plain words, and the block shows them in n8n. The run's stop
said "A step in the workflow engine failed." on Recent runs and in the troubleshooter, with our
words only in the failure text behind n8n's name for the stop. Now the first sentence of our words,
with the block, is the headline, and the rest is what to do."""

from typing import Any

from platform_api.monitoring.events import RunFailedData
from platform_api.monitoring.our_block_stops import (
    missing_field_words,
    read_our_block_stop,
    says_a_field_is_missing,
)
from platform_api.monitoring.troubleshooter import (
    answers,
    asks_the_model,
    explain_failure,
    what_happened,
)
from platform_api.orchestration.jira_tickets import QUERY_REFUSED
from platform_api.orchestration.n8n_calls import ExecutionFacts, FailedExecution, failure_words
from platform_api.shared import N8nExecutionId
from platform_api.wire import OwnError

FACTS = ExecutionFacts("wf1", "trigger", None, None, "v1")
BLOCK = "Read stale open tickets"
OUR_READ: dict[str, Any] = {
    "name": BLOCK,
    "type": "CUSTOM.wabRead",
    "typeVersion": 1,
    "parameters": {"source": "jira_tickets", "place": "OPS"},
}
N8N_JIRA: dict[str, Any] = {**OUR_READ, "type": "n8n-nodes-base.jira"}
JIRA_REFUSED = QUERY_REFUSED.format(project="OPS")
HEADLINE = f"Jira refused to read OPS in “{BLOCK}”."
WHAT_TO_DO = (
    "Check that Jira’s key on Settings, Systems can see the project, and the fields and values in "
    "the query."
)


def stopped(
    message: str,
    block: dict[str, Any] = OUR_READ,
    read_anything: bool = True,
    own: OwnError | None = None,
) -> str:
    failed = FailedExecution(N8nExecutionId("45"), FACTS, BLOCK, message, block, own_error=own)
    return failure_words(failed, read_anything)


def run_failed(message: str, block: str = BLOCK) -> RunFailedData:
    return RunFailedData(
        stage="working",
        reason="WorkflowNodeError",
        retryable=True,
        message=message,
        block=block,
    )


def test_our_block_s_stop_leads_with_our_words_and_the_block():
    assert stopped(JIRA_REFUSED) == f"{HEADLINE} {WHAT_TO_DO}"
    assert stopped(JIRA_REFUSED, read_anything=False) == (
        f"Stopped before it read anything. {HEADLINE} {WHAT_TO_DO}"
    )


def test_a_first_word_that_is_no_name_goes_on_in_lower_case():
    said = "Our platform did not answer. n8n tries again if this block has retries on."
    assert stopped(said) == (
        f"In “{BLOCK}”, our platform did not answer. n8n tries again if this block has retries on."
    )
    assert stopped("Acme can’t find it") == f"In “{BLOCK}”, Acme can’t find it."


def test_n8n_s_own_words_stay_n8n_s():
    """n8n's own block, and an expression n8n couldn't read in one of ours, speak in n8n's words."""
    assert stopped(JIRA_REFUSED, N8N_JIRA) == f"“{BLOCK}” failed in n8n: {JIRA_REFUSED}"
    assert stopped("invalid syntax", own="setting") == f"“{BLOCK}” failed in n8n: invalid syntax."


def test_the_troubleshooter_heads_our_block_s_stop_with_our_first_sentence():
    for message in (stopped(JIRA_REFUSED), stopped(JIRA_REFUSED, read_anything=False)):
        failure = run_failed(message)
        assert what_happened(failure) == HEADLINE
        advice = explain_failure(failure)
        assert advice.explanation == HEADLINE
        assert advice.suggestion.startswith(WHAT_TO_DO)
        assert not asks_the_model(failure), "our platform's words name the cause"


def test_words_that_name_another_block_are_not_read_as_ours():
    failure = run_failed(stopped(JIRA_REFUSED), block="Another block")
    assert what_happened(failure) == "“Another block” failed."


def test_a_read_refused_for_its_key_says_to_check_the_key():
    """#516: it said to change the query in n8n, and the key was what had to change."""
    said = "GitHub refused the read. Check GitHub’s key on Settings, Systems."
    failure = run_failed(stopped(said)).model_copy(update={"retryable": False})
    assert answers(failure).safe_to_retry == (
        "No. This kind of stop can’t be retried. Check GitHub’s key on Settings, Systems."
    )


def test_a_read_our_platform_refused_says_a_retry_won_t_help_and_to_change_it():
    """W16d item 7: the source refused the read itself, so the run can't be retried. Safe to
    retry says so in two short sentences, and the next step is Change it, never Retry."""
    for message in (stopped(JIRA_REFUSED), stopped(JIRA_REFUSED, read_anything=False)):
        failure = run_failed(message).model_copy(update={"retryable": False})
        assert what_happened(failure) == HEADLINE
        found = answers(failure)
        assert found.safe_to_retry == (
            "No. This kind of stop can’t be retried. Change the query or setting with Open in n8n."
        )
        assert (found.retry.possible, found.next) == (False, "change")
        advice = explain_failure(failure)
        assert advice.suggested_action == "change_it"
        assert "Retry" not in advice.suggestion
        assert not asks_the_model(failure)


def test_a_missing_field_says_its_likely_cause_and_to_change_the_step():
    said = missing_field_words("Propose a ticket", "tag_name", "Fetch releases")
    assert said == (
        "In “Propose a ticket”, the field “tag_name” is missing from what “Fetch releases” "
        "passed on."
    )
    failure = RunFailedData(
        reason="WorkflowNodeError",
        message=f"{said} “Post” ran, and it may have changed data in another system.",
        retryable=False,
        stage="working",
        block="Propose a ticket",
    )
    advice = explain_failure(failure)
    assert advice.explanation == said
    assert advice.likely_cause == (
        "The step has the field’s name wrong, or the source changed its data."
    )
    assert advice.suggested_action == "change_it"


def test_a_missing_field_is_read_back_whole_when_a_name_holds_a_full_stop():
    said = missing_field_words("Propose a ticket", "Ticket No. 5", "Get v1. releases")
    stop = read_our_block_stop(f"{said} “Post” ran.", "Propose a ticket")
    assert stop is not None
    assert (stop.headline, stop.rest, says_a_field_is_missing(stop)) == (said, "“Post” ran.", True)


def test_a_missing_field_never_says_nothing_was_written_once_a_write_block_ran():
    """The run can't be retried, so no check says what ran. The stop does."""
    said = missing_field_words("Create an issue", "tag", "Get releases")
    ran = "“Create an issue” ran, and it may have changed data in another system."
    for message, affected in ((f"{said} {ran}", ran), (said, "Nothing was written.")):
        failure = run_failed(message, "Create an issue").model_copy(update={"retryable": False})
        assert answers(failure).what_affected == affected


def test_a_refused_read_names_who_refused_and_what_before_the_block_and_no_code():
    """Walk 17: "In “Read stale open tickets”, Jira refused to read MOCK (400)." is now
    "Jira refused to read MOCK in “Read stale open tickets”." A run stopped before keeps the old
    words and is still read."""
    assert f"Jira refused to read OPS in “{BLOCK}”." == HEADLINE
    assert "(400)" not in stopped(JIRA_REFUSED)
    old = f"In “{BLOCK}”, Jira refused to read OPS (400). {WHAT_TO_DO}"
    assert read_our_block_stop(old, BLOCK) is not None
    new = read_our_block_stop(f"{HEADLINE} {WHAT_TO_DO}", BLOCK)
    assert new is not None and (new.headline, new.rest) == (HEADLINE, WHAT_TO_DO)


def test_an_old_stored_refused_read_shows_no_trailing_http_code():
    """W16h B13: runs stored before W16f read "Jira refused to read MOCK (400) in “block”." and
    "In “block”, Jira refused to read MOCK (400)." The code is dropped as they are shown."""
    stored = f"Jira refused to read OPS (400) in “{BLOCK}”. {WHAT_TO_DO}"
    new = read_our_block_stop(stored, BLOCK)
    assert new is not None and new.headline == HEADLINE
    older = read_our_block_stop(
        f"In “{BLOCK}”, Jira refused to read OPS (400). {WHAT_TO_DO}", BLOCK
    )
    assert older is not None and older.headline == HEADLINE
