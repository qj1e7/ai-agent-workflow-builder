"""The deploy page says a write "skips the Ask an Approver step on some paths" only of a write some path
reaches after a step. A write no step guards waits for nobody, so it says that (walk 4 of 4 Dec
2026, minor 7)."""

from platform_api.builder.asked_steps import ask_steps
from platform_api.builder.deploys import AskedWrite, write_words
from platform_api.builder.drafted_workflows import WHY_NOT
from platform_api.builder.layout import CREATE_TICKET, lay_out
from platform_api.orchestration.approvals import Refusal
from tests.test_layout import RELEASE_CHECK
from tests.test_use_case_plan import wired_to_no_answer


def test_a_write_no_step_guards_waits_for_nobody():
    unwired = wired_to_no_answer(lay_out(RELEASE_CHECK))

    words = write_words(AskedWrite(CREATE_TICKET, False), ask_steps(unwired))

    assert words == "runs with no approval on each run"


def test_a_write_a_step_guards_on_some_paths_says_some_paths_skip_it():
    guarded = ask_steps(lay_out(RELEASE_CHECK))

    words = write_words(AskedWrite(CREATE_TICKET, False), guarded)

    assert words == "skips the Ask an Approver step on some paths"


def test_a_write_a_step_guards_reads_as_a_sentence_after_its_name():
    """W16h A3: the approval page listed "HTTP Request Waits for an Approver" among the risks.
    It now reads as one sentence after the risks, as the sketch's does."""
    guarded = ask_steps(lay_out(RELEASE_CHECK))

    words = write_words(AskedWrite(CREATE_TICKET, True), guarded)

    assert words == "waits for an Approver on each run"


def test_someone_who_isn_t_an_approver_reads_that_only_an_approver_decides_a_deploy():
    """Walk 4, minor 16: the deploy page said "a set-up", a word ADR 0061 retired."""
    assert WHY_NOT[Refusal.NOT_AN_APPROVER] == "Only an Approver can decide a deploy."
