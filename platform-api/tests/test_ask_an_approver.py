"""Ask an Approver as a step an Operator chooses (ADR 0061, section 4, DG-ASK). With nothing
proposed it asks when one of n8n's own blocks that could change something comes after its Yes
exit, waits for one or two Approvers who are not parties, one after the other, carries the run on
by Yes with the items the Approvers saw, and stops by No or No answer. The count and what the step
guards come from the deploy record of the version that runs, never from the block's call."""

import json
from dataclasses import replace
from datetime import timedelta
from typing import Any, cast

import pytest

from platform_api.orchestration.approvals import Refusal, Verdict
from platform_api.orchestration.dispatch import WakeDecision, passed_on, wake_mac
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import (
    NO_YES,
    TEST_RUN_STOPS,
    AskCall,
    AskStep,
    Deployed,
    GuardedStep,
    NothingToChange,
    RecordCall,
    Recorded,
    Waiting,
    WriteAnswer,
)
from platform_api.orchestration.runs import (
    AwaitingApproval,
    Expired,
    Failed,
    Outcome,
    Pending,
    Rejected,
    Succeeded,
    Working,
)
from platform_api.orchestration.service import Decided, DecisionRefused
from platform_api.orchestration.store import RunRecord, Store
from platform_api.shared import ApprovalId, N8nExecutionId, RunId
from tests.support import ALICE, BOB, NOW, SPEC
from tests.test_n8n_calls import SAFE_BY_ALICE, WORKFLOW
from tests.test_n8n_wait import ERIN, NODE_KEY, PROPOSE, TWO_WORKING_DAYS_LATER, resume_url
from tests.test_n8n_write import Writes, w

pytestmark = pytest.mark.anyio

__all__ = ["w"]

ASK = "Ask an Approver"
LEAVERS = ({"username": "alee", "name": "Ann Lee"}, {"username": "bko", "name": "Ben Ko"})
REMOVE = GuardedStep("Remove leaver", "Could change data in GitLab", "GitLab", True)
TELL = GuardedStep("Tell the team", "Tells the team", "Teams", False)


def deployed_with(w: Writes, step: AskStep | None) -> None:
    """Alice deployed the version, and its record names the step, or none, as a record from
    before DG-ASK does."""
    asks = {} if step is None else {ASK: step}
    deployed = Deployed("dep_v1", ALICE.user_id, {}, asks=asks)
    w.workflows.versions["v1"] = replace(SAFE_BY_ALICE, deployed=deployed)


async def ask(w: Writes, execution: str = "101", *, propose: bool = False) -> object:
    if execution not in w.n8n.executions:
        w.started(execution)
    await w.call(execution, RecordCall(), "Record the run")
    if propose:
        await w.call(execution, PROPOSE, "Propose a change")
    return await w.call(execution, AskCall(resume_url(execution), LEAVERS), ASK)


def node_accepts(body: dict[str, Any], execution: str) -> bool:
    """Ask an Approver's own check of a wake (n8n-node-pack/src/nodes/AskForYes.node.ts)."""
    decision = cast(WakeDecision, body["decision"])
    request = ApprovalId(body["request_id"])
    mac = wake_mac(NODE_KEY, N8nExecutionId(execution), request, decision, body["items"])
    return body["mac"] == mac


async def test_a_step_that_guards_a_change_of_n8n_s_own_asks_with_nothing_proposed(w: Writes):
    deployed_with(w, AskStep(1, (REMOVE, TELL)))
    answer = await ask(w)
    approval_id = await w.approval_id()
    assert answer == Waiting(approval_id)
    run = await w.run()
    assert isinstance(run.state, AwaitingApproval) and run.state.on_yes == "carry_on"
    detail = await w.orchestrator.get_approval(approval_id, BOB)
    assert detail is not None
    assert (detail.proposal.actions, detail.asked.guards) == ((), (REMOVE, TELL))
    assert detail.asked.item_lines == (
        "username: alee, name: Ann Lee",
        "username: bko, name: Ben Ko",
    )
    assert await w.h.kinds(run.run_id) == ["run_created", "execution_linked", "approval_requested"]


@pytest.mark.parametrize("step", [AskStep(1, (TELL,)), None], ids=["only ours", "no record"])
async def test_a_step_with_nothing_proposed_and_no_change_of_n8n_s_after_it_asks_nobody(
    w: Writes, step: AskStep | None
):
    """The release check with no new release asks nobody, as before DG-ASK."""
    deployed_with(w, step)
    assert await ask(w) == NothingToChange()
    run = await w.run()
    assert run.state == Succeeded(run.run_id, Outcome.NOTHING_TO_WRITE, ())
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []


async def test_yes_carries_the_run_on_and_passes_on_exactly_the_items_the_approvers_saw(
    w: Writes,
):
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w)
    approval_id = await w.approval_id()
    assert isinstance(await w.decide(BOB), Decided)
    await w.tick()
    [(_, body)] = w.waits.posts
    assert (body["decision"], body["request_id"]) == ("yes", approval_id)
    assert json.loads(body["items"]) == list(LEAVERS) and body["items"] == passed_on(LEAVERS)
    assert node_accepts(body, "101")
    assert not node_accepts({**body, "items": passed_on(LEAVERS[:1])}, "101")
    run = await w.run()
    assert isinstance(run.state, Working) and run.state.execution == "101"
    assert (await w.h.kinds(run.run_id))[-1] == "execution_resumed"
    assert await w.call("101", RecordCall(), "Record again") == Recorded(goes_on=True)


async def test_a_call_from_the_waiting_execution_before_our_record_of_the_wake_takes_the_yes(
    w: Writes,
):
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w)
    w.waits.answer = "down"
    await w.decide(BOB)
    await w.tick()
    assert isinstance((await w.run()).state, AwaitingApproval)
    w.started("102")
    await w.call("102", RecordCall(), "Record the run")
    assert isinstance((await w.run_of("101")).state, AwaitingApproval), "only its own execution"
    assert await w.call("101", RecordCall(), "Record again") == Recorded(goes_on=True)
    assert isinstance((await w.run_of("101")).state, Working)


async def test_no_and_no_answer_stop_the_run_and_pass_on_nothing(w: Writes):
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w, "101")
    await w.decide(BOB, Verdict.DECLINE)
    await w.tick()
    assert isinstance((await w.run_of("101")).state, Rejected)
    w.started("102")
    await ask(w, "102")
    await w.tick(TWO_WORKING_DAYS_LATER - NOW)
    await w.tick()
    assert isinstance((await w.run_of("102")).state, Expired)
    assert [(b["decision"], b["items"]) for _, b in w.waits.posts] == [
        ("no", "[]"),
        ("no_answer", "[]"),
    ]
    assert all(node_accepts(b, e) for (_, b), e in zip(w.waits.posts, ("101", "102"), strict=True))


async def test_safety_two_approvers_decide_one_after_the_other_and_neither_is_a_party(
    w: Writes,
):
    """The sponsor's access review. Alice owns the workflow and deployed it, so the run is her
    work. The count is the record's: the block's call carries none."""
    deployed_with(w, AskStep(2, (REMOVE,)))
    await ask(w)
    approval_id = await w.approval_id()
    detail = await w.orchestrator.get_approval(approval_id, BOB)
    assert detail is not None and len(detail.request.policy.steps) == 2
    assert ALICE.user_id in detail.request.parties
    assert await w.decide(ALICE, step=0) == DecisionRefused(Refusal.OWN_WORK)
    assert isinstance(await w.decide(BOB, step=0), Decided)
    await w.tick()
    assert w.waits.posts == [], "one Approver is not enough"
    assert await w.decide(BOB, step=1) == DecisionRefused(Refusal.DECIDED_EARLIER_STEP)
    assert await w.decide(ALICE, step=1) == DecisionRefused(Refusal.OWN_WORK)
    assert isinstance(await w.decide(ERIN, step=1), Decided)
    await w.tick()
    assert [b["decision"] for _, b in w.waits.posts] == ["yes"]


async def test_safety_a_step_never_asks_fewer_approvers_than_the_run_s_own_policy(w: Writes):
    """A card's tool that needs two Approvers still gets two behind a step set to one."""
    two = replace(SPEC.approval_policy, steps=SPEC.approval_policy.steps * 2)
    w.workflows.spec = replace(SPEC, approval_policy=two)
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w)
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None and len(detail.request.policy.steps) == 2


async def test_with_a_proposal_the_step_binds_it_and_shows_what_it_guards(w: Writes):
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w, propose=True)
    run = await w.run()
    assert isinstance(run.state, AwaitingApproval) and run.state.on_yes == "act"
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None
    assert detail.request.digest == detail.proposal.digest and len(detail.proposal.actions) == 1
    assert detail.asked.guards == (REMOVE,)
    await w.decide(BOB)
    await w.tick()
    answer = await w.write()
    assert isinstance(answer, WriteAnswer) and (answer.made, answer.of) == (1, 1)


async def test_safety_a_test_run_stops_at_the_step_and_asks_nobody(w: Writes):
    deployed_with(w, AskStep(2, (REMOVE,)))
    run_id = RunId("run_test")
    record = RunRecord(
        run_id, SPEC, BOB.user_id, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
    )
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    assert await ask(w) == TEST_RUN_STOPS
    run = await w.run()
    assert run.state == Succeeded(run_id, Outcome.TEST_PASSED, ())
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    assert (await w.h.kinds(run_id))[-1] == "run_succeeded"


async def test_a_write_after_a_yes_to_carry_on_with_nothing_to_make_makes_nothing(w: Writes):
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w)
    await w.decide(BOB)
    await w.tick()
    assert await w.write() == WriteAnswer(0, 0, ())
    assert isinstance((await w.run()).state, Working)
    assert await w.tickets() == []


async def test_safety_a_change_proposed_after_a_yes_to_carry_on_is_never_made(w: Writes):
    """The Approver saw no proposal, so a change proposed after the step needs a yes of its own,
    and the run stops at the write."""
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w)
    await w.decide(BOB)
    await w.tick()
    await w.call("101", PROPOSE, "Propose a change")
    assert await w.write() == NO_YES
    assert isinstance((await w.run()).state, Failed)
    assert await w.tickets() == []


async def test_the_teams_card_names_the_next_steps_and_what_the_run_read(w: Writes):
    deployed_with(w, AskStep(2, (REMOVE,)))
    await ask(w)
    await w.tick()
    [message] = await w.h.teams.messages()
    assert message.text.startswith(
        f"A run of the {SPEC.use_case_name} needs an Approver. Its next steps wait until an "
        "Approver approves them."
    )
    card = json.dumps(message.card.model_dump(mode="json") if message.card else {})
    for said in (
        "wants to carry on",
        "Next steps",
        "Remove leaver",
        "Could change data in GitLab",
        "What the run read",
        "2 items",
        "username: alee, name: Ann Lee",
        "Who can decide, one after the other",
    ):
        assert said in card, said


async def test_safety_the_wake_keys_off_our_request_id_not_n8n_s_execution_id(w: Writes):
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w)
    await w.decide(BOB)
    await w.tick(timedelta(seconds=1))
    [(_, body)] = w.waits.posts
    assert body["request_id"] == await w.approval_id() != body["execution_id"]
    assert not node_accepts({**body, "request_id": "101"}, "101")
