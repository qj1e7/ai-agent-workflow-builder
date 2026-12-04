"""What the deploy page lists as passed names only the checks that apply to the workflow (walk 4
of 4 Dec 2026, minor 7). A workflow with no Ask an Approver step and no ticket read "An Approver
is asked before each ticket is made." and "Each change is proposed before the approval step."
under Passed."""

from dataclasses import replace

from platform_api.builder.cards import VERSION_CHECKER, VERSION_CHECKER_ID
from platform_api.builder.layout import lay_out, release_notice
from platform_api.builder.workflow_report import SetUp, workflow_report
from tests.test_layout import RELEASE_CHECK, SLACK
from tests.test_workflow_report import TEAM

TICKET = "An Approver is asked before each ticket is made."
STEP = {
    "No path asks for approval twice.",
    "Each change is proposed before the approval step.",
    "Each step after an approval takes its data from the items the Approvers saw.",
}


def passed(document: dict[str, object]) -> set[str]:
    cards = {VERSION_CHECKER_ID: VERSION_CHECKER}
    return {c.words for c in workflow_report(SetUp("n8n", document, cards), TEAM).passed}


def test_a_workflow_with_no_step_and_no_write_passes_no_check_about_either():
    told = passed(release_notice(RELEASE_CHECK, "langchain-ai/langgraph", "MOCK", SLACK))

    assert TICKET not in told
    assert not STEP & told


def test_a_workflow_with_the_step_before_its_ticket_passes_each_check_about_them():
    assert {TICKET, *STEP} <= passed(lay_out(RELEASE_CHECK))


def test_a_workflow_whose_step_was_removed_passes_no_check_about_the_step():
    assert not STEP & passed(lay_out(replace(RELEASE_CHECK, ask_before_writes=False)))
