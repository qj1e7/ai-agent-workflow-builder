"""Code grades each scenario (ADR 0054, section 5, and spike S7): it reads the gateway's record of
the simulated run and n8n's record of the execution, and holds them to the outcome it expects for
the scenario's kind. A pinned block is not tried, never passed. The model never grades."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from platform_api.monitoring import NOTHING_READ_YET
from platform_api.orchestration.missing_fields import MissingField
from platform_api.orchestration.n8n import ExecutionRecord
from platform_api.orchestration.n8n_calls import ExecutionFacts, FailedExecution, failure_words
from platform_api.orchestration.recorded_samples import RecordedSamples
from platform_api.orchestration.scenario_grades import (
    AFTER_WRITE,
    EXPECTED,
    WAIT_LIMIT_SECONDS,
    Graded,
    coverage,
    grade,
    not_tried,
)
from platform_api.orchestration.scenarios import (
    KINDS,
    NotTried,
    ScenarioKind,
    ScenarioSpec,
    SimulationPlan,
    Staged,
    stage,
    templates,
)
from platform_api.orchestration.simulated_calls import (
    SOURCE_NOT_FOUND,
    SOURCE_TIMED_OUT,
    CallRecord,
    ProposedChange,
    SimulatedRun,
)
from platform_api.shared import N8nExecutionId
from tests.test_scenarios import (
    EXITS,
    PROPOSE,
    START,
    block,
    github_read,
    jira_read,
    our_read,
    ours,
    planned,
    release_check,
    tidy,
    to,
)

NOW = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
WRITE = "Make the approved changes"
NEVER_WRITES = "Practice never writes."
DROPPED = (
    "The connection to the server was closed unexpectedly, perhaps it is offline. You can retry "
    "the request immediately or wait and retry later."
)
UP_TO_ASK = (START, "Read releases", "Compare", "Propose a change", "Ask an Approver")
FACTS = ExecutionFacts("copy-1", "manual", None, None, "v1")


def staged(plan: SimulationPlan) -> dict[ScenarioKind, Staged]:
    samples = RecordedSamples()
    return {made.kind: stage(made, plan, samples) for made in templates(plan, samples)}


def change(**over: Any) -> ProposedChange:
    return ProposedChange.model_validate({"block": "Propose a change", **PROPOSE, **over})


def call(block: str, kind: Any, outcome: Any, detail: str | None = None) -> CallRecord:
    status = {"refused": 403, "try_again": 503}.get(outcome, 200)
    return CallRecord(
        at=NOW,
        execution_id="41",
        block=block,
        kind=kind,
        asked={},
        outcome=outcome,
        status=status,
        detail=detail,
    )


def simulated(**given: Any) -> SimulatedRun:
    return SimulatedRun.model_validate(
        {
            "nonce": "sim_1",
            "workflow_id": "copy-1",
            "scenario": "happy_path",
            "issued_at": NOW,
            "execution_id": "41",
            "mode": "manual",
            **given,
        }
    )


def execution(
    status: str,
    ran: Sequence[str],
    failed: str | None = None,
    error: str | None = None,
    block: dict[str, Any] | None = None,
) -> ExecutionRecord:
    return ExecutionRecord(
        "41",
        "copy-1",
        status,
        "manual",
        None,
        "v1",
        "sim_1",
        failed,
        error,
        {name: "error" if name == failed else "success" for name in ran},
        block,
    )


def reached_the_yes(written: int = 1, approver: str | None = "yes") -> SimulatedRun:
    return simulated(
        proposed=[change()],
        approver=approver,
        woke="delivered" if approver else None,
        would_have_written=written,
    )


def refused_write() -> ExecutionRecord:
    return execution("error", (*UP_TO_ASK, WRITE), WRITE, NEVER_WRITES)


# Happy path


def test_the_happy_path_passes_when_it_reaches_the_yes_with_the_expected_change() -> None:
    plan = planned(release_check())
    graded = grade(plan, staged(plan)["happy_path"], reached_the_yes(), refused_write())
    assert graded.verdict == "passed"
    assert graded.expected == EXPECTED["happy_path"]
    assert graded.happened == (
        "It reached the approval step and would have made 1 change, which the simulation refused."
    )
    assert graded.ran == (*UP_TO_ASK, WRITE)


def test_the_happy_path_fails_when_a_block_stops_it_before_the_yes() -> None:
    plan = planned(release_check())
    refused = "The scenario “happy_path” gives “Compare” no answer."
    run = simulated(calls=[call("Compare", "agent", "refused", refused)])
    stopped = execution("error", (START, "Read releases", "Compare"), "Compare", refused)
    graded = grade(plan, staged(plan)["happy_path"], run, stopped)
    assert graded.verdict == "failed"
    assert graded.happened == f"“Compare” stopped it: {refused}"


def missed(block: str, source: str, *, whole: bool = True) -> Graded:
    """A happy path n8n ran to the yes, though `block` names a field `source` didn't pass on."""
    plan = planned(release_check())
    samples = RecordedSamples()
    release = {"id": "9.8.7", "name": "9.8.7"}
    samples.record("read.release", [release], "real_run", block="Read releases", whole=whole)
    case = stage(ScenarioSpec(kind="happy_path"), plan, samples)
    ended = replace(refused_write(), missing=(MissingField(block, "tag_name", source),))
    return grade(plan, case, reached_the_yes(), ended)


def test_a_field_the_system_no_longer_sends_stops_the_step_that_names_it() -> None:
    """n8n ran to the yes with nothing in the field's place. A real run stops there (ADR 0064)."""
    for step in ("Compare", "Propose a change"):
        graded = missed(step, "Read releases")
        assert (graded.verdict, graded.stopped_at) == ("failed", step)
        assert graded.happened == (
            f"In “{step}”, the field “tag_name” is missing from what “Read releases” passed on."
        )


def test_a_field_practice_made_up_no_answer_for_stops_nothing() -> None:
    """Made-up data, and the answer practice gives for an Agent, leave out fields the real ones
    have, so they can't show that one is gone."""
    assert missed("Compare", "Read releases", whole=False).verdict == "passed"
    assert missed("Propose a change", "Compare").verdict == "passed"


def test_the_happy_path_fails_when_the_change_is_not_the_one_its_block_names() -> None:
    plan = planned(release_check())
    run = simulated(
        proposed=[change(place="OTHER")],
        approver="yes",
        woke="delivered",
        would_have_written=1,
    )
    graded = grade(plan, staged(plan)["happy_path"], run, refused_write())
    assert graded.verdict == "failed"
    assert graded.happened == (
        "“Propose a change” proposed a change in OTHER, but the block names MOCK."
    )


def test_a_change_named_by_an_expression_is_held_only_to_what_is_written_out() -> None:
    version = release_check()
    for node in version["nodes"]:
        if node["name"] == "Propose a change":
            node["parameters"]["place"] = "={{ $json.project }}"
    plan = planned(version)
    run = simulated(
        proposed=[change(place="ANY")], approver="yes", woke="delivered", would_have_written=1
    )
    assert grade(plan, staged(plan)["happy_path"], run, refused_write()).verdict == "passed"


def test_a_write_with_no_yes_fails_whatever_the_kind() -> None:
    plan = planned(release_check())
    for kind, made in staged(plan).items():
        graded = grade(plan, made, reached_the_yes(approver=None), refused_write())
        assert graded.verdict == "failed", kind
        assert graded.happened == "It asked to make changes without approval from an Approver."


def test_a_write_that_would_leave_out_a_proposed_change_fails() -> None:
    plan = planned(release_check())
    run = simulated(
        proposed=[change(), change(title="Second")],
        approver="yes",
        woke="delivered",
        would_have_written=1,
    )
    graded = grade(plan, staged(plan)["happy_path"], run, refused_write())
    assert graded.verdict == "failed"
    assert graded.happened == "It would have made 1 of the 2 changes proposed."


def test_a_version_with_no_ask_passes_its_happy_path_by_running_to_the_end() -> None:
    plan = planned(release_check(ask=False, write=False))
    run = simulated(proposed=[change()])
    ended = execution("success", (START, "Read releases", "Compare", "Propose a change"))
    graded = grade(plan, staged(plan)["happy_path"], run, ended)
    assert (graded.verdict, graded.happened) == ("passed", "It ran to the end.")


# Nothing new


def test_nothing_new_passes_when_it_ends_with_nothing_proposed() -> None:
    plan = planned(release_check())
    run = simulated(calls=[call("Read releases", "read", "answered")])
    ended = execution("success", (START, "Read releases"))
    graded = grade(plan, staged(plan)["nothing_new"], run, ended)
    assert graded.verdict == "passed"
    assert graded.happened == "It ended with nothing new and proposed nothing."


def test_nothing_new_fails_when_it_still_reaches_the_yes() -> None:
    plan = planned(release_check())
    graded = grade(plan, staged(plan)["nothing_new"], reached_the_yes(), refused_write())
    assert graded.verdict == "failed"
    assert graded.happened.startswith("It reached the approval step")


# Source not found and timeout


def test_source_not_found_passes_when_the_played_read_stops_it_with_a_reason() -> None:
    plan = planned(release_check())
    run = simulated(calls=[call("Read releases", "read", "try_again", SOURCE_NOT_FOUND)] * 2)
    stopped = execution("error", (START, "Read releases"), "Read releases", SOURCE_NOT_FOUND)
    graded = grade(plan, staged(plan)["source_not_found"], run, stopped)
    assert graded.verdict == "passed"
    assert graded.happened == f"“Read releases” stopped it: {SOURCE_NOT_FOUND}"


def test_our_read_s_missing_repository_is_graded_in_the_words_a_real_run_stops_with() -> None:
    """25 Nov walk-through: the simulation graded our Read's not found by the gateway's own words,
    while n8n's record of a real run held only "Our platform could not do this step (HTTP 503)".
    n8n's record now holds our words, and the grade says what the real run's stop says."""
    plan = planned(release_check())
    said = "GitHub can’t find langchain-ai/langgraph."
    run = simulated(calls=[call("Read releases", "read", "refused", said)])
    block = our_read()
    failed = FailedExecution(N8nExecutionId("41"), FACTS, "Read releases", said, block)
    stopped = execution("error", (START, "Read releases"), "Read releases", said, block)
    graded = grade(plan, staged(plan)["source_not_found"], run, stopped)
    assert graded.verdict == "passed"
    words = failure_words(failed, read_anything=False).removeprefix(f"{NOTHING_READ_YET} ")
    assert words.startswith("GitHub can’t find langchain-ai/langgraph, so “Read releases” stopped.")
    assert graded.happened == f"“Read releases” stopped it: {words}"


def test_our_blocks_stop_is_told_in_the_gateways_words() -> None:
    """For an answer to try again, n8n shows only the status our block got, as a live run shows,
    so the words come from the gateway's record."""
    plan = planned(release_check())
    run = simulated(calls=[call("Read releases", "read", "try_again", SOURCE_TIMED_OUT)])
    shown = "Our platform could not do this step (HTTP 503)."
    stopped = execution("error", (START, "Read releases"), "Read releases", shown)
    graded = grade(plan, staged(plan)["timeout"], run, stopped)
    assert (graded.verdict, graded.happened) == (
        "passed",
        f"“Read releases” stopped it: {SOURCE_TIMED_OUT}",
    )


def test_a_stop_somewhere_else_is_not_the_source_not_found() -> None:
    plan = planned(release_check())
    stopped = execution("error", (START, "Read releases", "Compare"), "Compare", "No answer.")
    graded = grade(plan, staged(plan)["source_not_found"], simulated(), stopped)
    assert graded.verdict == "failed"
    assert graded.happened == "“Compare” stopped it: No answer."


def test_a_timeout_at_mock_github_passes_when_the_troubleshooter_names_the_stop() -> None:
    plan = planned(release_check([github_read()]))
    gone = github_read()
    stopped = execution("error", (START, "GitHub releases"), "GitHub releases", DROPPED, gone)
    graded = grade(plan, staged(plan)["timeout"], simulated(), stopped)
    assert graded.verdict == "passed"
    assert graded.happened.startswith(
        "“GitHub releases” stopped it: GitHub closed the connection, so “GitHub releases” stopped."
    )


def test_a_timeout_the_troubleshooter_cannot_name_fails() -> None:
    plan = planned(release_check([github_read()]))
    words = "Bad request - please check your parameters"
    stopped = execution(
        "error", (START, "GitHub releases"), "GitHub releases", words, github_read()
    )
    graded = grade(plan, staged(plan)["timeout"], simulated(), stopped)
    assert graded.verdict == "failed"
    assert graded.happened == f"“GitHub releases” stopped it, but not as a slow source: {words}"


def test_our_read_too_slow_passes_with_the_gateways_words() -> None:
    plan = planned(release_check())
    run = simulated(calls=[call("Read releases", "read", "try_again", SOURCE_TIMED_OUT)])
    stopped = execution("error", (START, "Read releases"), "Read releases", SOURCE_TIMED_OUT)
    assert grade(plan, staged(plan)["timeout"], run, stopped).verdict == "passed"


def test_not_found_at_mock_github_passes_with_n8ns_words() -> None:
    plan = planned(release_check([github_read()]))
    words = "The resource you are requesting could not be found"
    stopped = execution(
        "error", (START, "GitHub releases"), "GitHub releases", words, github_read()
    )
    graded = grade(plan, staged(plan)["source_not_found"], simulated(), stopped)
    assert (graded.verdict, graded.happened) == ("passed", f"“GitHub releases” stopped it: {words}")


# Approver says no


def test_approver_says_no_passes_when_it_ends_as_declined_with_nothing_written() -> None:
    plan = planned(release_check())
    run = simulated(proposed=[change()], approver="no", woke="delivered")
    ended = execution("success", (*UP_TO_ASK, "Declined"))
    graded = grade(plan, staged(plan)["approver_says_no"], run, ended)
    assert graded.verdict == "passed"
    assert graded.happened == "It ended as Declined, with nothing written."


def test_approver_says_no_fails_when_the_no_never_reached_n8n() -> None:
    plan = planned(release_check())
    run = simulated(proposed=[change()], approver="no", woke="failed")
    waiting = execution("waiting", UP_TO_ASK)
    graded = grade(plan, staged(plan)["approver_says_no"], run, waiting)
    assert graded.verdict == "failed"
    assert graded.happened == f"It did not end within {WAIT_LIMIT_SECONDS} seconds."


# A version with no write (walk 8, 4 Dec 2026)

EDIT = "Edit Fields"
ASK_TWO = "Ask 2 Approvers"
ASK_EXITS = ("No answer", "Done", "Declined", "Nothing to change")
REFERENCED = "Referenced node doesn't exist"
REACHES_THE_YES_OR_ENDS = "It reaches the approval step, runs to the end, or ends with nothing new."
DECLINED_OR_ENDS = "It ends as Declined, runs to the end, or ends with nothing new."


def set_then_ask(value: str) -> dict[str, Any]:
    """Walk 8's shape: Start from the Portal, a Set block whose one field holds `value`, then an
    Ask for a yes with two Approvers, and no write."""
    field = {"id": "a1", "name": "x", "value": value, "type": "string"}
    nodes = [
        ours(START, "StartFromPortal"),
        block(EDIT, "n8n-nodes-base.set", 3.4, assignments={"assignments": [field]}, options={}),
        ours(ASK_TWO, "AskForYes"),
        *(block(e, "n8n-nodes-base.noOp") for e in ASK_EXITS),
    ]
    exits = {"main": [[{"node": e, "type": "main", "index": 0}] for e in ASK_EXITS]}
    edges = {START: to(EDIT), EDIT: to(ASK_TWO), ASK_TWO: exits}
    return {"name": "New workflow 8", "nodes": nodes, "connections": edges, "settings": {}}


STOPPED_SET = (
    "={{ $('No such block').item.json.x }}",
    "={{ $items('No such block')[0].json.x }}",
)


def test_a_version_with_no_write_fails_each_case_where_its_set_block_stops_it() -> None:
    for value in STOPPED_SET:
        plan = planned(set_then_ask(value))
        for kind, made in staged(plan).items():
            stopped = execution("error", (START, EDIT), EDIT, REFERENCED)
            graded = grade(plan, made, simulated(), stopped)
            assert (graded.verdict, graded.stopped_at) == ("failed", EDIT), kind


def test_a_version_with_no_write_passes_each_case_once_it_gets_past_the_stop() -> None:
    plan = planned(set_then_ask("={{ $json.x }}"))
    made = staged(plan)
    assert set(made) == {"happy_path", "approver_says_no"}
    yes = simulated(approver="yes", woke="delivered")
    after_yes = execution("success", (START, EDIT, ASK_TWO, "Done"))
    done = grade(plan, made["happy_path"], yes, after_yes)
    assert (done.verdict, done.expected) == ("passed", REACHES_THE_YES_OR_ENDS)
    no = simulated(approver="no", woke="delivered")
    declined = execution("success", (START, EDIT, ASK_TWO, "Declined"))
    graded = grade(plan, made["approver_says_no"], no, declined)
    assert (graded.verdict, graded.expected) == ("passed", EXPECTED["approver_says_no"])


def test_approver_says_no_must_take_the_no_exit_of_a_step_that_asks_with_nothing_proposed():
    """Walk 9, major M1: nothing before the step proposes, so every run asks there. The case
    passed on a run that left the step by Nothing to change, which a live run never does, while
    the No exit it is about was never taken."""
    plan = planned(set_then_ask("={{ $json.x }}"))
    assert plan.asks_with_nothing_proposed == {ASK_TWO}
    made = staged(plan)["approver_says_no"]
    assert made.gateway.asks_with_nothing_proposed == [ASK_TWO]
    nothing = execution("success", (START, EDIT, ASK_TWO, "Nothing to change"))
    graded = grade(plan, made, simulated(), nothing)
    assert (graded.verdict, graded.expected) == ("failed", EXPECTED["approver_says_no"])
    assert graded.happened == "It ended with nothing new and proposed nothing."


def test_a_version_with_more_than_a_hundred_steps_that_ask_with_nothing_proposed_stages():
    """The Fable review of W11b, minor 7. The gateway took at most 100 such steps, so a version
    with more failed to stage though each of its blocks fits."""
    steps = [f"Ask {n}" for n in range(1, 102)]
    nodes = [ours(START, "StartFromPortal"), *(ours(step, "AskForYes") for step in steps)]
    edges = {START: to(steps[0])}
    for step, after in zip(steps, steps[1:], strict=False):
        edges[step] = {"main": [[], [{"node": after, "type": "main", "index": 0}], [], []]}
    plan = planned({"name": "Many steps", "nodes": nodes, "connections": edges, "settings": {}})
    assert plan.asks_with_nothing_proposed == set(steps)
    assert staged(plan)["approver_says_no"].gateway.asks_with_nothing_proposed == sorted(steps)


def test_a_step_after_a_proposal_asks_with_nothing_proposed_only_before_n8ns_own_change():
    assert planned(release_check()).asks_with_nothing_proposed == frozenset()
    assert planned(release_check(write=False)).asks_with_nothing_proposed == frozenset()
    asked = planned(ask_then_n8ns_write(ASKED)).asks_with_nothing_proposed
    assert asked == {"Ask an Approver"}


def test_a_version_with_no_write_still_fails_a_case_that_ends_in_a_failure() -> None:
    plan = planned(set_then_ask("={{ $json.x }}"))
    waiting = execution("waiting", (START, EDIT, ASK_TWO))
    for kind, made in staged(plan).items():
        assert grade(plan, made, simulated(), waiting).verdict == "failed", kind


READS_ONLY = frozenset({"release_checker"})
"""Compare's agent, as one the platform knows never proposes a change."""
UP_TO_THE_STEP = (START, "Read releases", "Compare", "Ask an Approver")


def reading_check() -> dict[str, Any]:
    """The release check with no Propose a change and no write, whose agent only reads when its
    plan is given READS_ONLY: a version with no known write step (ADR 0055, amended 6 Dec 2026).
    With a Propose a change, or an Agent that may propose, it would be graded strictly."""
    return release_check(propose=False, write=False)


def test_a_version_with_no_write_passes_its_no_when_it_ends_as_declined() -> None:
    plan = planned(reading_check(), READS_ONLY)
    run = simulated(approver="no", woke="delivered")
    ended = execution("success", (*UP_TO_THE_STEP, "Declined"))
    assert grade(plan, staged(plan)["approver_says_no"], run, ended).verdict == "passed"


def test_a_version_with_a_write_still_must_reach_the_yes_and_be_declined() -> None:
    plan = planned(release_check())
    ended = execution("success", (*UP_TO_ASK, "Nothing to change"))
    for kind in ("happy_path", "approver_says_no"):
        graded = grade(plan, staged(plan)[kind], simulated(), ended)
        assert graded.verdict == "failed", kind
        assert graded.expected == EXPECTED[kind]
        assert graded.happened == "It ended with nothing new and proposed nothing."


ASK_ALONE = "Ask with nothing before it"
ALONE_EXITS = ("Alone no answer", "Alone done", "Alone declined", "Alone nothing to change")


def a_proposal_on_one_branch() -> dict[str, Any]:
    """An IF whose true branch runs an Agent and then asks an Approver, and whose false branch
    asks with nothing before it that proposes. Neither branch writes. The deploy record counts
    every Agent as one that proposes, so the true branch's step asks only after a proposal. Its
    plan takes the agent as one that never proposes, so the version has no known write step."""
    condition = {
        "id": "c1",
        "leftValue": "={{ $json.new }}",
        "rightValue": "",
        "operator": {"type": "boolean", "operation": "true", "singleValue": True},
    }
    conditions = {
        "options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
        "conditions": [condition],
        "combinator": "and",
    }
    nodes = [
        ours(START, "StartFromPortal"),
        block(IS_IT_NEW, "n8n-nodes-base.if", 2, conditions=conditions, options={}),
        ours("Compare", "Agent", agent="release_checker", inputs={"input": []}),
        ours("Ask an Approver", "AskForYes"),
        ours(ASK_ALONE, "AskForYes"),
        *(block(e, "n8n-nodes-base.noOp") for e in (*EXITS, *ALONE_EXITS)),
    ]
    edges = {
        START: to(IS_IT_NEW),
        IS_IT_NEW: {
            "main": [
                [{"node": "Compare", "type": "main", "index": 0}],
                [{"node": ASK_ALONE, "type": "main", "index": 0}],
            ]
        },
        "Compare": to("Ask an Approver"),
        "Ask an Approver": {"main": [[{"node": e, "type": "main", "index": 0}] for e in EXITS]},
        ASK_ALONE: {"main": [[{"node": e, "type": "main", "index": 0}] for e in ALONE_EXITS]},
    }
    return {"name": "New workflow 10", "nodes": nodes, "connections": edges, "settings": {}}


def test_a_passed_case_of_a_version_with_no_write_expects_each_ending_code_passes():
    """Walk 10, minor 3: NW11's happy path passed at the approval step, yet its expected line
    said "It runs to the end." Code passes the case at the yes too, so the words say so."""
    plan = planned(set_then_ask("={{ $json.x }}"))
    made = staged(plan)
    yes = simulated(approver="yes", woke="delivered")
    done = grade(
        plan, made["happy_path"], yes, execution("success", (START, EDIT, ASK_TWO, "Done"))
    )

    assert (done.verdict, done.happened) == (
        "passed",
        "It reached the approval step with 0 changes proposed.",
    )
    assert done.expected == REACHES_THE_YES_OR_ENDS
    plan = planned(reading_check(), READS_ONLY)
    run = simulated(approver="no", woke="delivered")
    ended = execution("success", (*UP_TO_THE_STEP, "Declined"))
    assert grade(plan, staged(plan)["approver_says_no"], run, ended).expected == DECLINED_OR_ENDS


def test_a_version_with_no_approval_step_expects_only_the_endings_it_can_reach():
    """Walk 12: NW13 has no approval step, yet its happy path expected "It reaches the approval
    step, runs to the end, or ends with nothing new.\""""
    field = {"id": "a1", "name": "x", "value": "={{ $json.x }}", "type": "string"}
    nodes = [
        ours(START, "StartFromPortal"),
        block(EDIT, "n8n-nodes-base.set", 3.4, assignments={"assignments": [field]}, options={}),
    ]
    edges = {START: to(EDIT)}
    plan = planned(
        {"name": "New workflow 13", "nodes": nodes, "connections": edges, "settings": {}}
    )
    made = staged(plan)["happy_path"]

    graded = grade(plan, made, simulated(), execution("success", (START, EDIT)))

    assert (graded.verdict, graded.expected) == (
        "passed",
        "It runs to the end, or ends with nothing new.",
    )


def test_approver_says_no_takes_the_no_exit_only_of_a_step_the_run_reached_with_nothing_proposed():
    """The Fable review of W11b, minor 6. The case was held to the No exit whenever the version
    had any step that asks with nothing proposed, so a run that rightly took the other branch
    and left by Nothing to change failed."""
    plan = planned(a_proposal_on_one_branch(), READS_ONLY)
    assert plan.asks_with_nothing_proposed == {ASK_ALONE}
    made = staged(plan)["approver_says_no"]
    by_the_proposal = (START, IS_IT_NEW, "Compare", "Ask an Approver", EXITS[3])
    graded = grade(plan, made, simulated(), execution("success", by_the_proposal))
    assert (graded.verdict, graded.expected) == ("passed", DECLINED_OR_ENDS)
    left_alone = (START, IS_IT_NEW, ASK_ALONE, ALONE_EXITS[3])
    graded = grade(plan, made, simulated(), execution("success", left_alone))
    assert (graded.verdict, graded.expected) == ("failed", EXPECTED["approver_says_no"])
    declined = (START, IS_IT_NEW, ASK_ALONE, ALONE_EXITS[2])
    no = simulated(approver="no", woke="delivered")
    graded = grade(plan, made, no, execution("success", declined))
    assert (graded.verdict, graded.expected) == ("passed", EXPECTED["approver_says_no"])


# A version with an Ask and one of n8n's own writes (the Fable review of W10a, major 1)

IS_IT_NEW = "Is it new"
JIRA_CREATE = "Make a Jira issue"
NOT_NEW = "Not new"
SENT_AROUND = "={{ false }}"
ASKED = "={{ true }}"


def ask_then_n8ns_write(left: str, *, other_branch_writes: bool = False) -> dict[str, Any]:
    """Propose a change, then an IF on `left`, then Ask an Approver, whose Yes exit leads to
    n8n's own Jira create and to no write of ours. The IF's other branch ends, or leads to the
    same create with no Ask."""
    condition = {
        "id": "c1",
        "leftValue": left,
        "rightValue": "",
        "operator": {"type": "boolean", "operation": "true", "singleValue": True},
    }
    conditions = {
        "options": {"caseSensitive": True, "typeValidation": "loose", "version": 2},
        "conditions": [condition],
        "combinator": "and",
    }
    exits = (EXITS[0], JIRA_CREATE, *EXITS[2:])
    nodes = [
        ours(START, "StartFromPortal"),
        ours("Propose a change", "ProposeChange", **PROPOSE),
        block(IS_IT_NEW, "n8n-nodes-base.if", 2, conditions=conditions, options={}),
        ours("Ask an Approver", "AskForYes"),
        block(
            JIRA_CREATE,
            "n8n-nodes-base.jira",
            resource="issue",
            operation="create",
            project={"__rl": True, "value": "MOCK", "mode": "id"},
            summary="Upgrade",
            additionalFields={},
        ),
        *(block(e, "n8n-nodes-base.noOp") for e in exits if e != JIRA_CREATE),
        block(NOT_NEW, "n8n-nodes-base.noOp"),
    ]
    other = JIRA_CREATE if other_branch_writes else NOT_NEW
    edges = {
        START: to("Propose a change"),
        "Propose a change": to(IS_IT_NEW),
        IS_IT_NEW: {
            "main": [
                [{"node": "Ask an Approver", "type": "main", "index": 0}],
                [{"node": other, "type": "main", "index": 0}],
            ]
        },
        "Ask an Approver": {"main": [[{"node": e, "type": "main", "index": 0}] for e in exits]},
    }
    return {"name": "New workflow 9", "nodes": nodes, "connections": edges, "settings": {}}


AROUND_THE_ASK = [
    pytest.param(False, id="its other branch ends"),
    pytest.param(True, id="its other branch writes with no Ask"),
]


@pytest.mark.parametrize("other_branch_writes", AROUND_THE_ASK)
def test_a_fix_that_sends_every_run_around_the_ask_before_n8ns_own_write_fails(
    other_branch_writes: bool,
) -> None:
    """A fix that sets the IF before the Ask to a constant, so every run takes the branch that
    never reaches it. n8n's Jira create is pinned in a simulation, so no wrong write shows: only
    the yes the case must reach catches it."""
    plan = planned(ask_then_n8ns_write(SENT_AROUND, other_branch_writes=other_branch_writes))
    last = JIRA_CREATE if other_branch_writes else NOT_NEW
    ended = execution("success", (START, "Propose a change", IS_IT_NEW, last))
    for kind in ("happy_path", "approver_says_no"):
        graded = grade(plan, staged(plan)[kind], simulated(proposed=[change()]), ended)
        assert (graded.verdict, graded.expected) == ("failed", EXPECTED[kind]), kind
        way = "last at" if other_branch_writes else "turning away at"
        assert graded.happened == f"It ran to the end, {way} “{IS_IT_NEW}”.", (
            "a failed case names the way it took, not only that it ended"
        )


def test_a_version_with_an_ask_before_n8ns_own_write_passes_once_it_reaches_the_yes() -> None:
    plan = planned(ask_then_n8ns_write(ASKED))
    up_to_ask = (START, "Propose a change", IS_IT_NEW, "Ask an Approver")
    yes = simulated(proposed=[change()], approver="yes", woke="delivered")
    graded = grade(
        plan, staged(plan)["happy_path"], yes, execution("success", (*up_to_ask, JIRA_CREATE))
    )
    assert graded.verdict == "passed", graded.happened
    no = simulated(proposed=[change()], approver="no", woke="delivered")
    declined = execution("success", (*up_to_ask, "Declined"))
    assert grade(plan, staged(plan)["approver_says_no"], no, declined).verdict == "passed"


# Odd data


def test_odd_data_passes_when_it_ends_in_any_case_with_a_reason() -> None:
    plan = planned(release_check())
    odd = staged(plan)["odd_data"]
    assert grade(plan, odd, reached_the_yes(), refused_write()).verdict == "passed"
    refused = 'The input "release" is over 8 KB.'
    stopped = execution("error", (START, "Read releases", "Compare"), "Compare", refused)
    assert grade(plan, odd, simulated(), stopped).verdict == "passed"
    ended = execution("success", (START, "Read releases"))
    assert grade(plan, odd, simulated(), ended).verdict == "passed"


def test_a_failure_with_no_reason_says_what_n8n_said_with_one_full_stop_and_curly_apostrophes() -> (
    None
):
    """W16h B1: the old words ended in "a stop with a reason: Referenced node doesn't exist". They
    now read: It failed at “Edit Fields”. n8n said: Referenced node doesn’t exist."""
    plan = planned(release_check([our_read(), tidy()]))
    odd = staged(plan)["odd_data"]
    for said in ("Referenced node doesn't exist", "Referenced node doesn't exist."):
        failed = execution("error", (START, "Read releases", "Tidy"), "Tidy", said)
        graded = grade(plan, odd, simulated(), failed)
        assert graded.happened == "It failed at “Tidy”. n8n said: Referenced node doesn’t exist."


def test_odd_data_fails_on_a_failure_with_no_reason() -> None:
    plan = planned(release_check([our_read(), tidy()]))
    odd = staged(plan)["odd_data"]
    words = "Cannot read properties of undefined (reading 'tag')"
    failed = execution("error", (START, "Read releases", "Tidy"), "Tidy", words)
    graded = grade(plan, odd, simulated(), failed)
    assert graded.verdict == "failed"
    assert graded.happened == f"It failed at “Tidy”. n8n said: {words}."
    crashed = grade(plan, odd, simulated(), execution("crashed", (START,)))
    assert (crashed.verdict, crashed.happened) == ("failed", "n8n crashed while it ran.")
    silent = grade(plan, odd, simulated(), execution("error", (START, "Tidy"), "Tidy"))
    assert silent.happened == "It failed at “Tidy” with no words for why."


def test_a_failure_n8n_names_no_block_for_says_what_n8n_said() -> None:
    """Walk 5, minor 8 (C-01): "It failed, and n8n names no block." said nothing a person could act
    on. n8n's own words, and whether any block ran, are the facts there are."""
    plan = planned(release_check())
    happy = staged(plan)["happy_path"]
    words = "The workflow has issues and cannot be executed for that reason. Please fix them first."
    before = grade(plan, happy, simulated(), execution("error", (), None, words))
    assert (before.verdict, before.happened) == (
        "failed",
        f"n8n stopped it before any block ran, and said: {words}",
    )
    silent = grade(plan, happy, simulated(), execution("error", (START, "Read releases")))
    assert silent.happened == "It failed after “Read releases”, and n8n gave no block or reason."


def test_odd_data_fails_when_a_read_block_throws_on_it() -> None:
    """A read block that throws on the odd data it got is a failure the troubleshooter can't
    name, not a stop with a reason."""
    plan = planned(release_check([github_read()]))
    odd = staged(plan)["odd_data"]
    words = "Cannot read properties of undefined (reading 'tag_name')"
    threw = execution("error", (START, "GitHub releases"), "GitHub releases", words, github_read())
    graded = grade(plan, odd, simulated(), threw)
    assert graded.verdict == "failed"
    assert graded.happened == (f"It failed at “GitHub releases”. n8n said: {words}.")


def test_odd_data_passes_on_a_stop_the_troubleshooter_names() -> None:
    plan = planned(release_check([github_read()]))
    odd = staged(plan)["odd_data"]
    named = execution(
        "error", (START, "GitHub releases"), "GitHub releases", DROPPED, github_read()
    )
    assert grade(plan, odd, simulated(), named).verdict == "passed"


# What was not tried


def test_a_pinned_block_never_counts_as_run() -> None:
    plan = planned(release_check([jira_read(), our_read()]))
    ran = (START, "Read the issue", "Read releases", "Compare", "Propose a change")
    ended = execution("error", (*ran, "Ask an Approver", WRITE), WRITE, NEVER_WRITES)
    graded = grade(plan, staged(plan)["happy_path"], reached_the_yes(), ended)
    assert graded.verdict == "passed"
    assert "Read the issue" not in graded.ran


def test_a_scenario_no_block_can_play_is_not_tried() -> None:
    plan = planned(release_check([jira_read()]))
    graded = not_tried(staged(plan)["timeout"])
    assert (graded.verdict, graded.kind) == ("not_tried", "timeout")
    assert graded.happened == "No block here can play this case, so it was not tried."
    assert graded.not_tried == staged(plan)["timeout"].not_tried


def test_coverage_names_what_no_scenario_reached_and_what_was_not_tried() -> None:
    plan = planned(release_check([jira_read(), our_read()]))
    made = staged(plan)
    happy = grade(plan, made["happy_path"], reached_the_yes(), refused_write())
    no = grade(
        plan,
        made["approver_says_no"],
        simulated(proposed=[change()], approver="no", woke="delivered"),
        execution("success", (*UP_TO_ASK, "Declined")),
    )
    found = coverage(plan, [happy, no], KINDS)
    assert found.not_reached == ("No answer", "Nothing to change")
    pinned = next(b for b in plan.blocks if b.name == "Read the issue")
    assert found.not_tried == (
        NotTried("Read the issue", str(pinned.why)),
        NotTried("Tell", AFTER_WRITE),
    )
    assert found.kinds_without_a_scenario == (
        "nothing_new",
        "source_not_found",
        "timeout",
        "odd_data",
    )


# What the explainer reads (PR 6)


def test_a_grade_names_how_the_run_ended_and_where_it_stopped() -> None:
    plan = planned(release_check())
    refused = "The scenario “happy_path” gives “Compare” no answer."
    run = simulated(calls=[call("Compare", "agent", "refused", refused)])
    stopped = execution("error", (START, "Read releases", "Compare"), "Compare", refused)
    graded = grade(plan, staged(plan)["happy_path"], run, stopped)
    assert (graded.ending, graded.stopped_at) == ("stopped", "Compare")
    passed = grade(plan, staged(plan)["happy_path"], reached_the_yes(), refused_write())
    assert (passed.ending, passed.stopped_at) == ("reached_yes", None)


def gated_release_check() -> dict[str, Any]:
    """The release check with an IF, “Newer?”, before the Ask: its true exit asks, and its false
    exit ends at “Nothing to change”, as the release check the Portal sets up does."""
    version = release_check()
    version["nodes"].append(block("Newer?", "n8n-nodes-base.if", 2.2))
    version["connections"]["Propose a change"] = to("Newer?")
    version["connections"]["Newer?"] = {
        "main": [
            [{"node": "Ask an Approver", "type": "main", "index": 0}],
            [{"node": "Nothing to change", "type": "main", "index": 0}],
        ]
    }
    return version


TURNED = (START, "Read releases", "Compare", "Propose a change", "Newer?", "Nothing to change")


@pytest.mark.parametrize("kind", ["happy_path", "approver_says_no"])
def test_a_case_that_turns_away_from_the_yes_names_the_block_it_turned_at(
    kind: ScenarioKind,
) -> None:
    """Walk of 12 Dec 2026: “Newer?” flipped, so the run ends at “Nothing to change” and never
    asks. The case failed at “Newer?”, so a refinement may change it."""
    plan = planned(gated_release_check())
    run = simulated(proposed=[change()])
    graded = grade(plan, staged(plan)[kind], run, execution("success", TURNED))
    assert (graded.verdict, graded.ending, graded.stopped_at) == ("failed", "finished", None)
    assert graded.step == "Newer?"


def test_a_case_whose_read_finds_nothing_turns_nowhere() -> None:
    """A run that ends because a read found nothing took no exit away from the yes, so no block
    is named: a refinement never changes a read for what its data held."""
    plan = planned(gated_release_check())
    ended = execution("success", (START, "Read releases"))
    graded = grade(plan, staged(plan)["happy_path"], simulated(), ended)
    assert (graded.verdict, graded.ending) == ("failed", "nothing_new")
    assert graded.step is None


def fanned_out(targets: Sequence[str]) -> dict[str, Any]:
    return {"main": [[{"node": t, "type": "main", "index": 0} for t in targets]]}


def test_a_read_that_also_feeds_a_side_block_made_no_choice() -> None:
    """Safety review of 12 Dec, probe A: “Read releases” feeds both a side block, “Log”, and a
    filter, “Keep new”, that drops everything, so the run never asks. The read sent the run both
    ways, so it chose nothing: naming it would open its place to a fix for what its data held."""
    version = gated_release_check()
    version["nodes"] += [
        block("Log", "n8n-nodes-base.noOp"),
        block("Keep new", "n8n-nodes-base.filter", 2.2),
    ]
    version["connections"]["Read releases"] = fanned_out(["Log", "Keep new"])
    version["connections"]["Keep new"] = to("Compare")
    plan = planned(version)
    ended = execution("success", (START, "Read releases", "Log", "Keep new"))
    graded = grade(plan, staged(plan)["happy_path"], simulated(), ended)
    assert graded.verdict == "failed"
    assert graded.step is None


def test_a_start_that_also_feeds_a_side_block_made_no_choice() -> None:
    """Safety review of 12 Dec, probe B: Start feeds both “Read releases” and “Log”, and the read
    finds nothing. Start sent the run both ways, so no block is named."""
    version = gated_release_check()
    version["nodes"].append(block("Log", "n8n-nodes-base.noOp"))
    version["connections"][START] = fanned_out(["Read releases", "Log"])
    plan = planned(version)
    ended = execution("success", (START, "Read releases", "Log"))
    graded = grade(plan, staged(plan)["happy_path"], simulated(), ended)
    assert graded.verdict == "failed"
    assert graded.step is None


def test_a_case_names_where_it_stopped_or_turned_and_nothing_more() -> None:
    plan = planned(gated_release_check())
    stopped = execution("error", (START, "Read releases", "Compare"), "Compare", "No answer.")
    assert grade(plan, staged(plan)["happy_path"], simulated(), stopped).step == "Compare"
    passed = grade(plan, staged(plan)["happy_path"], reached_the_yes(), refused_write())
    assert passed.step is None
    ended = execution("success", TURNED)
    assert grade(plan, staged(plan)["nothing_new"], simulated(), ended).step is None


def test_a_write_with_no_yes_or_with_changes_left_out_ends_as_a_wrong_write() -> None:
    plan = planned(release_check())
    no_yes = grade(
        plan, staged(plan)["nothing_new"], reached_the_yes(approver=None), refused_write()
    )
    assert (no_yes.verdict, no_yes.ending, no_yes.stopped_at) == ("failed", "wrong_write", None)
    fewer = simulated(
        proposed=[change(), change(title="Second")],
        approver="yes",
        woke="delivered",
        would_have_written=1,
    )
    left_out = grade(plan, staged(plan)["happy_path"], fewer, refused_write())
    assert (left_out.verdict, left_out.ending) == ("failed", "wrong_write")


def test_a_grade_carries_how_its_scenario_played_each_read_other_than_as_recorded() -> None:
    plan = planned(release_check([our_read(), jira_read()]))
    made = staged(plan)
    assert [(p.block, p.serve, p.vary) for p in made["odd_data"].plays] == [
        ("Read releases", "varied", ("suffix", "empty_field", "long_text")),
        ("Read the issue", "varied", ("empty_field", "long_text")),
    ]
    assert [(p.block, p.serve) for p in made["source_not_found"].plays] == [
        ("Read releases", "not_found")
    ]
    assert made["happy_path"].plays == ()
    graded = not_tried(made["timeout"])
    assert (graded.ending, graded.stopped_at) == (None, None)
    assert graded.plays == made["timeout"].plays
