from datetime import UTC, datetime, timedelta
from typing import NamedTuple

import pytest

from platform_api.monitoring import ActionLine, user_actor
from platform_api.monitoring.events import WriteActionDoneData
from platform_api.orchestration.runs import (
    CALLBACK_LIFETIME,
    DEADLINES,
    LEG_STEPS,
    PLANNER,
    REFEREE_TABLE,
    STEP_LEG,
    Acting,
    AwaitingApproval,
    Begin,
    Caller,
    Failed,
    Failure,
    FailureReason,
    Leg,
    Outcome,
    Pending,
    Proposed,
    Refuse,
    Rejected,
    Replay,
    ResumeAct,
    ResumeWork,
    RunState,
    Skipped,
    Stage,
    StepName,
    Succeeded,
    Supersede,
    Verdict,
    Working,
    WriteDone,
    created_events,
    linked_events,
    referee,
    run_created,
    skipped_events,
    state_name,
    unread_in,
    working_on,
)
from platform_api.shared import (
    WRITE_STOP_ADVICE,
    ApprovalId,
    Digest,
    N8nExecutionId,
    ProposalId,
    RunId,
    UserId,
)
from platform_api.wire import ApprovalStepView

RUN = RunId("run_1")
PROPOSAL = ProposalId("prp_1")
APPROVAL = ApprovalId("apr_1")
HOLDER = N8nExecutionId("41")
OTHER = N8nExecutionId("42")
NOW = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=1)
AGENT_DOWN = Failure(FailureReason.AGENT_ERROR, "GitHub was unavailable", retryable=True)
WRITE_DOWN = Failure(FailureReason.WRITE_FAILED, "Jira timed out", retryable=True)
ALICE = user_actor(UserId("alice"), "Alice")
TICKET = WriteDone("jira", "create_ticket", "MOCK-1", (UserId("bob"),))

PENDING_UNCLAIMED = Pending(RUN, 1, None, NOW)
PENDING = Pending(RUN, 1, HOLDER, NOW)
WORKING = Working(RUN, HOLDER, 1, 1, NOW, NOW)
PROPOSED = Proposed(RUN, PROPOSAL, HOLDER, 1, NOW)
AWAITING = AwaitingApproval(RUN, PROPOSAL, APPROVAL)
ACTING_UNCLAIMED = Acting(RUN, PROPOSAL, APPROVAL, 1, None, NOW)
ACTING = Acting(RUN, PROPOSAL, APPROVAL, 1, HOLDER, NOW)
WRITTEN = Succeeded(RUN, Outcome.WRITTEN, (TICKET,))
NOTHING_WRITTEN = Succeeded(RUN, Outcome.NOTHING_TO_WRITE, ())
REJECTED = Rejected(RUN, PROPOSAL, APPROVAL, UserId("bob"), 0)
FAILED = Failed(RUN, Stage.WORKING, AGENT_DOWN, ResumeWork(2))
WAITING_RUN = RunId("run_0")
SKIPPED = Skipped(RUN, WAITING_RUN)

STOP = Replay(False)
GO_ON = Replay(True)
SUPERSEDED = Supersede(HOLDER)
REFUSED = Refuse(fails_run=False)
REFUSED_AND_FAILED = Refuse(fails_run=True)


class Row(NamedTuple):
    name: str
    state: RunState
    caller: N8nExecutionId
    run_agents: Verdict
    ask_approval: Verdict
    write_action: Verdict


TABLE = [
    Row("failed, any caller", FAILED, OTHER, STOP, STOP, STOP),
    Row("rejected, any caller", REJECTED, OTHER, STOP, STOP, STOP),
    Row("skipped, any caller", SKIPPED, HOLDER, STOP, STOP, STOP),
    Row("pending unclaimed", PENDING_UNCLAIMED, OTHER, Begin(), REFUSED, REFUSED),
    Row("pending, the claimant", PENDING, HOLDER, Begin(), REFUSED_AND_FAILED, REFUSED_AND_FAILED),
    Row("pending, another execution", PENDING, OTHER, SUPERSEDED, REFUSED, REFUSED),
    Row("working, the claimant", WORKING, HOLDER, Begin(), REFUSED_AND_FAILED, REFUSED_AND_FAILED),
    Row("working, another execution", WORKING, OTHER, SUPERSEDED, SUPERSEDED, REFUSED),
    Row("proposed, the claimant", PROPOSED, HOLDER, GO_ON, Begin(), REFUSED_AND_FAILED),
    Row("proposed, another execution", PROPOSED, OTHER, SUPERSEDED, SUPERSEDED, REFUSED),
    Row("awaiting approval, any caller", AWAITING, HOLDER, STOP, STOP, REFUSED),
    Row("acting unclaimed", ACTING_UNCLAIMED, OTHER, STOP, STOP, Begin()),
    Row("acting, the claimant", ACTING, HOLDER, STOP, STOP, Begin()),
    Row("acting, another execution", ACTING, OTHER, STOP, STOP, SUPERSEDED),
    Row("succeeded after a write", WRITTEN, HOLDER, STOP, STOP, STOP),
    Row("succeeded with nothing written", NOTHING_WRITTEN, HOLDER, STOP, STOP, REFUSED),
]


@pytest.mark.parametrize(
    ("state", "caller", "step", "expected"),
    [
        pytest.param(row.state, row.caller, step, expected, id=f"{row.name}: {step.value}")
        for row in TABLE
        for step, expected in zip(StepName, row[3:], strict=True)
    ],
)
def test_referee(state: RunState, caller: N8nExecutionId, step: StepName, expected: Verdict):
    assert referee(state, step, caller) == expected


def test_referee_table_covers_every_step_and_state():
    states = (
        PENDING,
        WORKING,
        PROPOSED,
        AWAITING,
        ACTING,
        WRITTEN,
        NOTHING_WRITTEN,
        REJECTED,
        FAILED,
        SKIPPED,
    )
    for state in states:
        for step in StepName:
            for caller in (HOLDER, OTHER):
                referee(state, step, caller)


def test_a_superseded_call_in_proposed_matches_one_row_only():
    matching = [
        row for row in REFEREE_TABLE if row.matches(PROPOSED, StepName.RUN_AGENTS, Caller.OTHER)
    ]
    assert len(matching) == 1


def kinds(events) -> list[str]:
    return [e.kind for e in events]


def test_start_emits_created_then_dispatched():
    events = created_events("uc_1", 1, "LangGraph releases", ALICE, 1)
    assert kinds(events) == ["run_created", "leg_dispatched"]
    assert events[0].actor == ALICE
    assert events[1].data.model_dump() == {"leg": "work", "attempt": 1}


@pytest.mark.parametrize(
    "moved_events",
    [created_events("uc_1", 1, "LangGraph releases", ALICE, 1)[1:], AWAITING.approve(NOW).events],
)
def test_dispatched_summary_says_queued_because_the_engine_has_not_been_called_yet(moved_events):
    [dispatched] = moved_events
    assert dispatched.kind == "leg_dispatched"
    assert "queued" in dispatched.summary
    assert "sent" not in dispatched.summary


def test_pending_begins_work_with_the_working_deadline():
    moved = PENDING_UNCLAIMED.begin_work(HOLDER, NOW)
    assert moved.state == Working(
        RUN, HOLDER, 1, 1, NOW + DEADLINES[Working], NOW + CALLBACK_LIFETIME
    )
    assert moved.state.task_id == "run_1/work/1"
    assert kinds(moved.events) == ["step_started"]
    assert moved.events[0].data.model_dump() == {
        "step": "run_agents",
        "n8n_execution_id": "41",
        "try_number": 1,
    }


def test_working_retries_the_step_on_the_same_execution():
    moved = WORKING.retry_step()
    assert moved.state == Working(RUN, HOLDER, 1, 2, NOW, NOW)
    assert moved.state.task_id == WORKING.task_id
    assert kinds(moved.events) == ["step_retried"]
    assert moved.events[0].data.model_dump()["try_number"] == 2


def test_working_proposes_then_finishes_the_step():
    line = ActionLine(connector="jira", operation="create_ticket", line="Create Jira ticket")
    moved = WORKING.propose(PROPOSAL, Digest("sha256:x"), (line,), PLANNER, "2 new releases", NOW)
    assert moved.state == Proposed(
        RUN, PROPOSAL, HOLDER, 1, NOW + DEADLINES[Proposed], summary="2 new releases"
    )
    assert kinds(moved.events) == ["write_action_proposed", "step_finished"]
    assert moved.events[0].actor == PLANNER
    assert moved.events[1].data.model_dump()["outcome"] == "proposed"


def test_a_summary_that_is_already_a_sentence_keeps_one_full_stop():
    line = ActionLine(connector="jira", operation="create_ticket", line="Create Jira ticket")
    said = "langchain-ai/langgraph has 2 new releases since 1.2.14: 1.2.16 and 1.2.15."
    moved = WORKING.propose(PROPOSAL, Digest("sha256:x"), (line,), PLANNER, said, NOW)
    assert moved.events[1].summary == f"Workflow step run_agents finished: {said}"
    nothing = WORKING.finish_with_nothing_to_write("Nothing new since 1.2.16.")
    assert [event.summary for event in nothing.events] == [
        "Workflow step run_agents finished: Nothing new since 1.2.16.",
        "The run succeeded. There was nothing to write: Nothing new since 1.2.16.",
    ]


def test_working_with_nothing_to_write_succeeds():
    moved = WORKING.finish_with_nothing_to_write("No new releases since 1.2.16")
    assert moved.state == NOTHING_WRITTEN
    assert kinds(moved.events) == ["step_finished", "run_succeeded"]
    assert moved.events[0].data.model_dump()["outcome"] == "nothing_to_write"
    assert moved.events[1].data.model_dump() == {"outcome": "nothing_to_write"}


def test_proposed_opens_the_approval_and_ends_the_work_leg():
    step = ApprovalStepView(index=0, label="Team approver", status="open")
    moved = PROPOSED.open_approval(APPROVAL, [step], "/approvals/apr_1")
    assert moved.state == AWAITING
    assert kinds(moved.events) == ["step_started", "approval_requested", "step_finished"]
    assert moved.events[2].data.model_dump()["outcome"] == "approval_opened"


def test_approval_moves_to_acting_and_dispatches_the_act_leg():
    moved = AWAITING.approve(NOW)
    assert moved.state == Acting(RUN, PROPOSAL, APPROVAL, 1, None, NOW + DEADLINES[Acting])
    assert kinds(moved.events) == ["leg_dispatched"]
    assert moved.events[0].data.model_dump() == {"leg": "act", "attempt": 1}


def test_rejection_ends_the_run():
    moved = AWAITING.reject(UserId("bob"), "Bob", 0)
    assert moved.state == REJECTED
    assert kinds(moved.events) == ["run_rejected"]
    assert moved.events[0].data.model_dump() == {"by": "bob", "step": 0, "reason": None}
    assert moved.events[0].summary == "Bob declined the request. Nothing was written."


def test_a_rejection_with_a_reason_carries_it_and_says_it():
    moved = AWAITING.reject(UserId("bob"), "Bob", 0, "Wrong version")
    assert moved.state == REJECTED
    assert moved.events[0].data.model_dump() == {"by": "bob", "step": 0, "reason": "Wrong version"}
    assert moved.events[0].summary == (
        "Bob declined the request. Nothing was written. Reason: Wrong version."
    )


def test_acting_claims_the_act_leg_then_succeeds():
    claimed = ACTING_UNCLAIMED.begin_write(HOLDER)
    assert claimed.state == ACTING
    assert kinds(claimed.events) == ["step_started"]
    moved = claimed.state.succeed(HOLDER, (TICKET,), "Created MOCK-1")
    assert moved.state == WRITTEN
    assert kinds(moved.events) == ["write_action_done", "step_finished", "run_succeeded"]
    assert moved.events[0].data.model_dump()["approved_by"] == ["bob"]
    assert moved.events[2].data.model_dump() == {"outcome": "written"}


@pytest.mark.parametrize(
    ("state", "stage", "resume"),
    [
        pytest.param(PENDING, Stage.PENDING, ResumeWork(2), id="pending"),
        pytest.param(WORKING, Stage.WORKING, ResumeWork(2), id="working"),
        pytest.param(PROPOSED, Stage.PROPOSED, ResumeWork(2), id="proposed"),
        pytest.param(ACTING, Stage.ACTING, ResumeAct(PROPOSAL, APPROVAL, 2), id="acting"),
    ],
)
def test_failing_keeps_where_to_resume(state, stage, resume):
    moved = state.fail(AGENT_DOWN)
    assert moved.state == Failed(RUN, stage, AGENT_DOWN, resume)
    assert kinds(moved.events) == ["run_failed"]
    assert moved.events[0].data.model_dump() == {
        "stage": stage.value,
        "reason": "AgentError",
        "retryable": True,
        "message": "GitHub was unavailable",
        "block": None,
    }


@pytest.mark.parametrize(
    "message",
    ["UpstreamUnavailable: Could not check LangGraph: GitHub returned 503", "n8n said no."],
)
def test_a_failure_reads_with_one_closing_full_stop(message: str):
    moved = WORKING.fail(Failure(FailureReason.AGENT_ERROR, message, retryable=True))
    summary = moved.events[0].summary
    assert summary.endswith(". You can retry.")
    assert ".." not in summary


WRITE_REFUSED = Failure(
    FailureReason.WRITE_FAILED, "jira create_ticket was refused", retryable=False
)
UNBOUND = Failure(FailureReason.UNBOUND_INTENT, "The template has no binding", retryable=False)


def test_a_stop_at_the_write_step_says_to_look_for_the_ticket_first():
    summary = ACTING.fail(WRITE_REFUSED).events[0].summary
    assert summary.endswith(" " + WRITE_STOP_ADVICE)
    assert "Start a new run." not in summary


def test_a_stop_before_the_write_step_still_advises_a_new_run():
    assert WORKING.fail(UNBOUND).events[0].summary.endswith(" Start a new run.")


def test_a_retryable_stop_at_the_write_step_says_retry():
    assert ACTING.fail(WRITE_DOWN).events[0].summary.endswith(" You can retry.")


ENGINE_GONE = Failure(
    FailureReason.TIMED_OUT,
    "The workflow engine did not come back while the run was acting",
    retryable=True,
)


def test_a_stop_at_the_write_step_nobody_can_account_for_is_never_retried():
    """Walk 5, minor 4 (run_01M8ZEY46TV28T20ZEXHHV7JVE): after the yes the workflow engine didn't
    come back, so nobody can say from the run whether the change was made, yet the run offered a
    plain retry. Only the write gateway's own answer is retried, which asks again with its key."""
    moved = ACTING.fail(ENGINE_GONE)
    assert moved.events[0].data.model_dump()["retryable"] is False
    assert moved.events[0].summary.endswith(" " + WRITE_STOP_ADVICE)
    kept_before = Failed(RUN, Stage.ACTING, ENGINE_GONE, ResumeAct(PROPOSAL, APPROVAL, 2))
    assert not kept_before.retryable, "a run kept as retryable before this rule"
    assert ACTING.fail(WRITE_DOWN).state.retryable
    assert WORKING.fail(AGENT_DOWN).state.retryable


def test_retry_after_a_work_leg_failure_starts_the_work_leg_again():
    moved = FAILED.retry(ALICE, LATER)
    assert isinstance(moved.state, Pending)
    assert moved.state == Pending(RUN, 2, None, LATER + DEADLINES[Pending])
    fresh = moved.state.begin_work(OTHER, LATER).state
    assert fresh.task_id == "run_1/work/2"
    assert fresh.task_id != WORKING.task_id
    assert kinds(moved.events) == ["run_retried", "leg_dispatched"]
    assert moved.events[0].actor == ALICE
    assert moved.events[1].data.model_dump() == {"leg": "work", "attempt": 2}


def test_retry_after_an_act_leg_failure_keeps_the_approval():
    failed = ACTING.fail(WRITE_DOWN).state
    moved = failed.retry(ALICE, LATER)
    assert moved.state == Acting(RUN, PROPOSAL, APPROVAL, 2, None, LATER + DEADLINES[Acting])
    assert moved.events[1].data.model_dump() == {"leg": "act", "attempt": 2}


def test_deadlines_cover_the_retry_budgets_in_the_design():
    expected = {
        Pending: timedelta(minutes=4),
        Working: timedelta(minutes=8),
        Proposed: timedelta(minutes=3),
        Acting: timedelta(minutes=8),
    }
    assert expected == DEADLINES


def test_each_step_belongs_to_one_leg():
    assert LEG_STEPS[Leg.WORK] == (StepName.RUN_AGENTS, StepName.ASK_APPROVAL)
    assert LEG_STEPS[Leg.ACT] == (StepName.WRITE_ACTION,)
    assert set(STEP_LEG) == set(StepName)


def test_a_written_ticket_carries_where_people_open_it():
    linked = WriteDone("jira", "create_ticket", "MOCK-1", (UserId("bob"),), "/jira/MOCK-1")
    moved = ACTING_UNCLAIMED.begin_write(HOLDER).state.succeed(HOLDER, (linked,), "Created MOCK-1")
    data = moved.events[0].data.model_dump()
    assert (data["external_reference"], data["url"]) == ("MOCK-1", "/jira/MOCK-1")


def test_an_event_from_before_links_still_reads_with_no_url():
    old = {"connector": "jira", "operation": "create_ticket", "external_reference": "MOCK-1"}
    assert WriteActionDoneData.model_validate({**old, "approved_by": ["bob"]}).url is None


def test_the_software_a_check_could_not_read_stays_with_the_run_to_its_end():
    unread = ("FastAPI", "PostgreSQL")
    waiting = AwaitingApproval(RUN, PROPOSAL, APPROVAL, "summary", unread)
    acting = waiting.approve(NOW).state.claim(HOLDER)
    failed = acting.fail(WRITE_DOWN).state
    retried = failed.retry(ALICE, LATER).state
    assert isinstance(retried, Acting)
    written = retried.succeed(HOLDER, (TICKET,), "Created MOCK-1").state
    declined = waiting.reject(UserId("bob"), "Bob", 0).state
    for state in (waiting, acting, failed, retried, written, declined):
        assert unread_in(state) == unread, type(state).__name__
    assert unread_in(NOTHING_WRITTEN) == ()
    assert unread_in(FAILED) == (), "a failed check never reached an approval"


CREATED = run_created("uc_1", 1, "LangGraph releases", ALICE, "schedule")


def test_a_run_n8n_started_works_on_that_execution_from_the_first_call():
    moved = linked_events(CREATED, HOLDER, "trigger")
    assert kinds(moved) == ["run_created", "execution_linked"]
    assert moved[1].data.model_dump() == {"execution_id": "41", "mode": "trigger"}
    assert working_on(RUN, HOLDER, 1, NOW) == Working(
        RUN, HOLDER, 1, 1, NOW + DEADLINES[Working], NOW + CALLBACK_LIFETIME
    )


def test_a_run_that_finds_another_waiting_for_a_yes_is_skipped_and_names_it():
    moved = skipped_events(CREATED, HOLDER, "trigger", WAITING_RUN)
    assert kinds(moved) == ["run_created", "execution_linked", "run_skipped"]
    assert moved[2].summary == "An earlier run is still waiting for approval."
    assert moved[2].data.model_dump() == {"waiting_run_id": "run_0"}
    assert state_name(SKIPPED) == "skipped"
    assert unread_in(SKIPPED) == ()


def test_a_pending_run_joins_the_execution_its_start_began():
    moved = PENDING_UNCLAIMED.link(HOLDER, "webhook", NOW)
    assert moved.state == working_on(RUN, HOLDER, 1, NOW)
    assert kinds(moved.events) == ["execution_linked"]


def test_a_pending_run_is_skipped_while_another_waits_for_a_yes():
    moved = PENDING_UNCLAIMED.skip(HOLDER, "webhook", WAITING_RUN)
    assert moved.state == SKIPPED
    assert kinds(moved.events) == ["execution_linked", "run_skipped"]


def test_each_node_call_moves_the_working_deadline_on():
    working = working_on(RUN, HOLDER, 1, NOW)
    assert working.touch(LATER) == Working(
        RUN, HOLDER, 1, 1, LATER + DEADLINES[Working], NOW + CALLBACK_LIFETIME
    )


def test_a_test_run_n8n_ran_to_its_end_never_says_it_reached_an_approval_step():
    """Walk 4, major 1: a test run of a workflow with no Ask an Approver step read "Test run
    passed up to the approval step." A run that no block of ours called never reached one."""
    moved = PENDING.passed_test()

    assert moved.state == Succeeded(RUN, Outcome.TEST_PASSED, ())
    assert [e.summary for e in moved.events] == ["Test run passed. Nothing was written."]
