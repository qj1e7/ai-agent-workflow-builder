"""The deploy page says "Some paths skip the Ask an Approver step" only of a write some path
reaches after a step. A write no step guards waits for nobody, so it says that (walk 4 of 4 Dec
2026, minor 7)."""

from platform_api.builder.asked_steps import ask_steps
from platform_api.builder.deploys import AskedWrite, write_words
from platform_api.builder.layout import CREATE_TICKET, lay_out
from tests.test_layout import RELEASE_CHECK
from tests.test_use_case_plan import wired_to_no_answer


def test_a_write_no_step_guards_waits_for_nobody():
    unwired = wired_to_no_answer(lay_out(RELEASE_CHECK))

    words = write_words(AskedWrite(CREATE_TICKET, False), ask_steps(unwired))

    assert words == "Nothing waits for an Approver on each run"


def test_a_write_a_step_guards_on_some_paths_says_some_paths_skip_it():
    guarded = ask_steps(lay_out(RELEASE_CHECK))

    words = write_words(AskedWrite(CREATE_TICKET, False), guarded)

    assert words == "Some paths skip the Ask an Approver step"
