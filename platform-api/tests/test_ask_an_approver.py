"""Ask an Approver as a step an Operator chooses (ADR 0061, section 4, DG-ASK). With nothing
proposed it asks when nothing before it proposes, or when one of n8n's own blocks that could
change something comes after its Yes exit (walk 9, major M1). It waits for one or two Approvers
who are not parties, one after the other, carries the run on by Yes with the items the Approvers
saw, and stops by No or No answer. The count and what the step guards come from the deploy record
of the version that runs, never from the block's call."""

import json
from dataclasses import replace
from datetime import timedelta
from typing import Any, cast

import pytest

from platform_api.builder.asked_steps import ask_steps
from platform_api.orchestration.approvals import Refusal, Verdict
from platform_api.orchestration.dispatch import WakeDecision, passed_on, wake_mac
from platform_api.orchestration.n8n_call_book import CallBook
from platform_api.orchestration.n8n_calls import (
    ASKED_ITEMS_LIMIT,
    NO_YES,
    NOT_THE_RUNNING_BLOCK,
    STEP_NOT_IN_RECORD,
    TEST_RUN_STOPS,
    AskCall,
    AskStep,
    Deployed,
    GuardedStep,
    NodeCall,
    NothingToChange,
    RecordCall,
    Recorded,
    Refused,
    TryLater,
    Waiting,
    WriteAnswer,
    too_much_to_show,
)
from platform_api.orchestration.runs import (
    DEADLINES,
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
from platform_api.orchestration.workflow_check import ASK_EXITS
from platform_api.orchestration.write_actions import digest
from platform_api.shared import ApprovalId, N8nExecutionId, RunId
from tests.support import ALICE, BOB, NOW, SPEC
from tests.test_access_review import access_review
from tests.test_n8n_calls import SAFE_BY_ALICE, WORKFLOW
from tests.test_n8n_wait import ERIN, NODE_KEY, PROPOSE, TWO_WORKING_DAYS_LATER, resume_url
from tests.test_n8n_write import Writes, w
from tests.test_scenarios import block, ours, to
from tests.test_workflow_report import fastapi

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
        "Username: alee · Name: Ann Lee",
        "Username: bko · Name: Ben Ko",
    )
    assert await w.h.kinds(run.run_id) == ["run_created", "execution_linked", "approval_requested"]


async def test_the_release_check_with_nothing_proposed_still_leaves_by_nothing_to_change(
    w: Writes,
):
    """Its Version checker proposes before the step on every path, so a run that proposed nothing
    has nothing to ask about, as before DG-ASK. Only our write follows the step."""
    step = ask_steps(fastapi())[ASK]
    assert step.after_a_proposal and not step.asks_with_nothing_proposed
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
    assert message.text.startswith(f"{SPEC.use_case_name}: approve its next steps")
    # As the card says it: JSON would write the dot between fields as \u00b7.
    card = json.dumps(
        message.card.model_dump(mode="json") if message.card else {}, ensure_ascii=False
    )
    for said in (
        "approve its next steps",
        "Next steps",
        "Remove leaver",
        "Could change data in GitLab",
        "What the run read",
        "2 items",
        "Username: alee · Name: Ann Lee",
    ):
        assert said in card, said
    # Who decides is on the request page, where the Approvers decide (ADR 0075, amended 20 Dec
    # 2026). The card names it there.
    assert "Two different Approvers decide" not in card
    [also] = [one for one in card.split('"') if one.startswith("Also on the request page:")]
    assert "Who decides" in also, also


async def test_safety_the_wake_keys_off_our_request_id_not_n8n_s_execution_id(w: Writes):
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w)
    await w.decide(BOB)
    await w.tick(timedelta(seconds=1))
    [(_, body)] = w.waits.posts
    assert body["request_id"] == await w.approval_id() != body["execution_id"]
    assert not node_accepts({**body, "request_id": "101"}, "101")


def running(w: Writes, execution: str, block: str) -> None:
    """n8n's own record of the execution says `block` runs now."""
    w.n8n.executions[execution] = replace(w.n8n.executions[execution], running=block)


async def test_safety_a_block_that_claims_another_step_s_name_is_refused(w: Writes):
    """The security review of DG-ASK: the call's name picks the step, so n8n's own record of the
    running block must confirm it before the deploy record is read."""
    deployed_with(w, AskStep(2, (REMOVE,)))
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    running(w, "101", "Ask the team lead")
    answer = await w.calls.call(
        NodeCall(N8nExecutionId("101"), ASK, AskCall(resume_url("101"), LEAVERS))
    )
    assert answer == NOT_THE_RUNNING_BLOCK
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    assert isinstance((await w.run()).state, Working)


@pytest.mark.parametrize("block", ["Ask the team lead", "Ask 2 Approvers 2"])
async def test_safety_a_step_the_record_doesn_t_name_stops_the_run_and_asks_nobody(
    w: Writes, block: str
):
    """Never one Approver, never Nothing to change: a step the deploy record doesn't name has no
    count the platform trusts."""
    deployed_with(w, AskStep(2, (REMOVE,)))
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    answer = await w.call("101", AskCall(resume_url("101"), LEAVERS), block)
    assert answer == STEP_NOT_IN_RECORD
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    run = await w.run()
    assert isinstance(run.state, Failed) and run.state.failure.message == STEP_NOT_IN_RECORD.detail


async def test_safety_a_record_whose_steps_aren_t_worked_out_yet_asks_nobody_yet(w: Writes):
    """A record from before DG-ASK, until the deploys' worker works its steps out."""
    deployed = Deployed("dep_v1", ALICE.user_id, {}, asks=None)
    w.workflows.versions["v1"] = replace(SAFE_BY_ALICE, deployed=deployed)
    assert isinstance(await ask(w), TryLater)
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    assert isinstance((await w.run()).state, Working)


WIDE = {f"field_{n}": f"value {n}" for n in range(12)} | {"note": "x" * 500}


async def test_safety_the_page_shows_every_field_in_full_and_yes_passes_on_only_that(w: Writes):
    deployed_with(w, AskStep(1, (REMOVE,)))
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    await w.call("101", AskCall(resume_url("101"), (WIDE, LEAVERS[0])), ASK)
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None
    shown = [{f.name: f.value for f in item} for item in detail.asked.shown]
    assert shown == [WIDE, LEAVERS[0]]
    await w.decide(BOB)
    await w.tick()
    [(_, body)] = w.waits.posts
    assert json.loads(body["items"]) == shown, "nothing passes on that the page didn't show"


TOKEN = "token=" + "abcdefgh1"


@pytest.mark.parametrize(
    ("item", "where"),
    [
        ({"user": "alee", "pat": "ghp_" + "a" * 36}, "in its field “pat”"),
        ({"user": "alee", "note": "Basic " + "plan2024x"}, "in its field “note”"),
        ({"targets": {"ids": ["u1", "u2"], "ref": TOKEN}}, "in its field “targets”"),
        ({"user": "alee", "more": {TOKEN: "x"}}, "in its field “more”"),
        ({"user": "alee", TOKEN: "x"}, "in a field’s name"),
    ],
)
async def test_safety_an_item_holding_something_shaped_like_a_key_stops_the_run_and_is_never_kept(
    w: Writes, item: dict[str, Any], where: str
):
    """The security review of DG-ASK, major 1: a field hidden on the page still passed on in
    full, so the Approvers approved what they never saw. Nothing is ever hidden now: the run stops
    at the ask, as for too much to show, and the items are never kept."""
    deployed_with(w, AskStep(2, (REMOVE,)))
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    answer = await w.call("101", AskCall(resume_url("101"), (LEAVERS[0], item)), ASK)
    words = (
        f"Item 2 holds something shaped like a key {where}. An Approver must see every item in "
        "full, and a key is never shown, so the run stops here and nobody is asked. Leave it out "
        "before the step."
    )
    assert answer == Refused(422, words)
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    run = await w.run()
    assert isinstance(run.state, Failed) and run.state.failure.message == words
    await w.tick()
    assert await w.h.teams.messages() == []


async def test_safety_an_ask_too_large_to_show_in_full_stops_the_run_in_plain_words(w: Writes):
    deployed_with(w, AskStep(1, (REMOVE,)))
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    many = tuple({"username": f"user{n}"} for n in range(ASKED_ITEMS_LIMIT + 1))
    answer = await w.call("101", AskCall(resume_url("101"), many), ASK)
    words = too_much_to_show(many)
    assert answer == Refused(413, words)
    assert words.startswith(
        f"This run brings {ASKED_ITEMS_LIMIT + 1} items to the step, and an Approver can be "
        f"shown at most {ASKED_ITEMS_LIMIT}"
    )
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    run = await w.run()
    assert isinstance(run.state, Failed) and run.state.failure.message == words


async def test_the_access_review_example_asks_two_approvers_before_its_removal(w: Writes):
    """The step as the deploy record of tests/golden/n8n/access_review.json names it."""
    step = ask_steps(access_review())["Ask 2 Approvers"]
    w.workflows.versions["v1"] = replace(
        SAFE_BY_ALICE,
        deployed=Deployed("dep_v1", ALICE.user_id, {}, asks={"Ask 2 Approvers": step}),
    )
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    answer = await w.call("101", AskCall(resume_url("101"), LEAVERS), "Ask 2 Approvers")
    assert isinstance(answer, Waiting)
    detail = await w.orchestrator.get_approval(answer.request_id, BOB)
    assert detail is not None and len(detail.request.policy.steps) == 2
    assert [g.block for g in detail.asked.guards] == ["Remove from group", "Tell the team"]
    await w.decide(BOB, step=0)
    await w.decide(ERIN, step=1)
    await w.tick()
    [(_, body)] = w.waits.posts
    assert (body["decision"], json.loads(body["items"])) == ("yes", list(LEAVERS))


async def test_an_item_with_broken_text_gets_a_plain_refusal_and_stops_the_run(w: Writes):
    """The Fable review of DG-ASK, minor 6: a lone surrogate, which JSON allows and UTF-8 can't
    write, crashed the ask with a 500 that n8n retried."""
    deployed_with(w, AskStep(1, (REMOVE,)))
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    broken = {"name": "Ann " + chr(0xD800)}
    answer = await w.call("101", AskCall(resume_url("101"), (LEAVERS[0], broken)), ASK)
    words = (
        "Item 2 holds broken text that can’t be shown, so the run stops here and nobody is "
        "asked. Fix or leave out that field before the step."
    )
    assert answer == Refused(422, words)
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
    run = await w.run()
    assert isinstance(run.state, Failed) and run.state.failure.message == words


async def test_a_retried_run_s_new_execution_gets_its_own_new_request(w: Writes):
    """The Fable review of DG-ASK, minor 1: a run that stops after a Yes to carry on, as at n8n's
    own block, is retried from the start in a new execution. Its ask must not replay the first
    execution's approved request, which nothing would wake it for, so it waited for good."""
    deployed_with(w, AskStep(2, (REMOVE,)))
    await ask(w, "101")
    first = await w.approval_id()
    await w.decide(BOB, step=0)
    await w.decide(ERIN, step=1)
    await w.tick()
    assert isinstance((await w.run_of("101")).state, Working)
    await w.tick(DEADLINES[Working] + timedelta(seconds=1))
    assert isinstance((await w.run_of("101")).state, Failed)
    w.retried("102", of="101")
    await w.call("102", RecordCall(), "Record the run")
    answer = await w.call("102", AskCall(resume_url("102"), LEAVERS), ASK)
    assert isinstance(answer, Waiting) and answer.request_id != first
    run = await w.run_of("102")
    assert isinstance(run.state, AwaitingApproval) and run.state.approval_id == answer.request_id
    detail = await w.orchestrator.get_approval(answer.request_id, BOB)
    assert detail is not None and len(detail.request.policy.steps) == 2
    for step, by in enumerate((BOB, ERIN)):
        decided = await w.orchestrator.decide(
            answer.request_id, by, step, Verdict.APPROVE, detail.request.digest
        )
        assert isinstance(decided, Decided)
    await w.tick()
    assert [(b["execution_id"], b["request_id"]) for _, b in w.waits.posts] == [
        ("101", first),
        ("102", answer.request_id),
    ]


async def test_a_yes_to_another_request_of_the_run_never_moves_the_run_on(w: Writes):
    """Planner plan step 1: a decision moves only the request it names. A run waits on one
    request, and a yes to any other open request of the same run is recorded on that request
    and leaves the run waiting, so a page showing one request can't carry on another."""
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w, "101")
    waited_on = await w.approval_id()
    async with w.h.db.transaction("orchestration") as uow:
        request = await Store().load_approval(uow, waited_on)
        assert request is not None
        other = replace(request, id=ApprovalId("apr_other"))
        await Store().insert_approval(uow, other)
    decided = await w.orchestrator.decide(other.id, BOB, 0, Verdict.APPROVE, other.digest)
    assert isinstance(decided, Decided)
    await w.tick()
    run = await w.run_of("101")
    assert isinstance(run.state, AwaitingApproval) and run.state.approval_id == waited_on
    assert w.waits.posts == []


async def test_a_request_with_nothing_proposed_binds_the_steps_and_items_its_approvers_saw(
    w: Writes,
):
    """The Fable review of DG-ASK, minor 2: its digest was the empty proposal's, the same for
    every such request, so a decision named nothing the Approver saw."""
    deployed_with(w, AskStep(1, (REMOVE,)))
    await ask(w, "101")
    first = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert first is not None and first.request.digest != digest(())
    await w.decide(BOB, Verdict.DECLINE)
    await w.tick()
    w.started("102")
    await w.call("102", RecordCall(), "Record the run")
    answer = await w.call("102", AskCall(resume_url("102"), LEAVERS[:1]), ASK)
    assert isinstance(answer, Waiting)
    second = await w.orchestrator.get_approval(answer.request_id, BOB)
    assert second is not None and second.request.digest != first.request.digest
    stale = await w.orchestrator.decide(
        answer.request_id, BOB, 0, Verdict.APPROVE, first.request.digest
    )
    assert stale == DecisionRefused(Refusal.STALE_DIGEST)


@pytest.mark.parametrize("propose", [True, False], ids=["proposed", "nothing proposed"])
async def test_safety_a_test_run_of_a_version_only_tried_stops_at_the_step_and_asks_nobody(
    w: Writes, propose: bool
):
    """The Fable review of DG-ASK, minor 4: a version tried beside the one in use has no deploy
    record to name its steps, so its test run stopped at the step as failed, where it stopped
    as passed before DG-ASK. Nothing names what the step guards, so the test stops there."""
    w.workflows.versions["v1"] = replace(SAFE_BY_ALICE, deployed=None, trial=None)
    run_id = RunId("run_test")
    record = RunRecord(
        run_id, SPEC, BOB.user_id, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
    )
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    assert await ask(w, propose=propose) == TEST_RUN_STOPS
    run = await w.run()
    assert run.state == Succeeded(run_id, Outcome.TEST_PASSED, ())
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []


async def test_the_page_tells_a_number_from_text_that_reads_the_same(w: Writes):
    """The Fable review of DG-ASK, minor 5: the number 5 and the text "5" both read 5, and null
    read like the text "null"."""
    item = {
        "code": "5",
        "count": 5,
        "said": "null",
        "gone": None,
        "on": True,
        "ids": ["u1"],
        "more": {"a": 1},
    }
    deployed_with(w, AskStep(1, (REMOVE,)))
    w.started("101")
    await w.call("101", RecordCall(), "Record the run")
    await w.call("101", AskCall(resume_url("101"), (item,)), ASK)
    detail = await w.orchestrator.get_approval(await w.approval_id(), BOB)
    assert detail is not None
    [fields] = detail.asked.shown
    assert [(f.name, f.value, f.kind) for f in fields] == [
        ("code", "5", "text"),
        ("count", "5", "number"),
        ("said", "null", "text"),
        ("gone", "null", "empty"),
        ("on", "true", "true_or_false"),
        ("ids", '["u1"]', "list"),
        ("more", '{"a": 1}', "fields"),
    ]


# Walk 9, major M1: a step with nothing before it that proposes

EDIT, EDITED = "Edit Fields", "Edit Fields1"
BY_HAND = "When clicking ‘Execute workflow’"


def new_workflow_8() -> dict[str, Any]:
    """Walk 9's New workflow 8 as its version 2 is stored: started by hand or from the Portal,
    Record the run, an Edit Fields, then Ask an Approver set to 2, whose Yes exit leads to a
    second Edit Fields. Nothing before the step proposes a change, and nothing after it changes
    anything outside n8n."""

    def edit(name: str, field: str, value: str) -> dict[str, Any]:
        assignment = {"id": f"id-{field}", "name": field, "type": "string", "value": value}
        return block(name, "n8n-nodes-base.set", 3.4, assignments={"assignments": [assignment]})

    nodes = [
        block(BY_HAND, "n8n-nodes-base.manualTrigger"),
        ours("Start from the Portal", "StartFromPortal"),
        ours("Record the run", "RecordTheRun"),
        edit(EDIT, "status", "ok"),
        ours(ASK, "AskForYes", approvers=2),
        edit(EDITED, "approved", "yes"),
    ]
    connections = {
        BY_HAND: to("Record the run"),
        "Start from the Portal": to("Record the run"),
        "Record the run": to(EDIT),
        EDIT: to(ASK),
        ASK: {"main": [[], [{"node": EDITED, "type": "main", "index": 0}]]},
    }
    return {"name": "New workflow 8", "nodes": nodes, "connections": connections, "settings": {}}


def led_to(document: dict[str, Any], step: str, exit_: str) -> list[str]:
    """The blocks n8n runs when the step leaves by this exit (AskForYes.node.ts, EXITS)."""
    outputs = document["connections"][step]["main"]
    index = ASK_EXITS.index(exit_)
    return [link["node"] for link in outputs[index]] if index < len(outputs) else []


def test_a_step_with_nothing_before_it_that_proposes_asks_with_nothing_proposed():
    step = ask_steps(new_workflow_8())[ASK]
    assert step == AskStep(2, (), after_a_proposal=False)
    assert step.asks_with_nothing_proposed


def test_safety_a_step_some_path_reaches_with_no_proposal_before_it_asks():
    """Deny by default: a run on the path around the Version checker proposed nothing, and the
    step can't tell which path it came by."""
    document = fastapi()
    document["connections"]["Read release"]["main"][0].append(
        {"node": "Newer?", "type": "main", "index": 0}
    )
    assert ask_steps(document)[ASK].asks_with_nothing_proposed


def test_safety_a_turned_off_block_proposes_nothing():
    document = fastapi()
    next(n for n in document["nodes"] if n["name"] == "Compare")["disabled"] = True
    assert ask_steps(document)[ASK].asks_with_nothing_proposed


async def test_safety_new_workflow_8_asks_two_approvers_and_yes_carries_on_to_its_next_step(
    w: Writes,
):
    """Walk 9, major M1: it left by Nothing to change, so nobody was asked and “Edit Fields1”
    never ran, while every page said each run waits for 2 Approvers. The two Approvers come one
    after the other, and neither is a party: Alice deployed it."""
    deployed_with(w, ask_steps(new_workflow_8())[ASK])
    answer = await ask(w)
    approval_id = await w.approval_id()
    assert answer == Waiting(approval_id)
    run = await w.run()
    assert isinstance(run.state, AwaitingApproval) and run.state.on_yes == "carry_on"
    assert await w.decide(ALICE, step=0) == DecisionRefused(Refusal.OWN_WORK)
    assert isinstance(await w.decide(BOB, step=0), Decided)
    await w.tick()
    assert w.waits.posts == [], "one Approver is not enough"
    assert await w.decide(BOB, step=1) == DecisionRefused(Refusal.DECIDED_EARLIER_STEP)
    assert isinstance(await w.decide(ERIN, step=1), Decided)
    await w.tick()
    [(_, body)] = w.waits.posts
    assert (body["decision"], json.loads(body["items"])) == ("yes", list(LEAVERS))
    assert node_accepts(body, "101")
    assert led_to(new_workflow_8(), ASK, "Yes") == [EDITED]
    run = await w.run()
    assert isinstance(run.state, Working) and run.state.execution == "101"


async def test_new_workflow_8_leaves_by_no_when_an_approver_declines(w: Writes):
    deployed_with(w, ask_steps(new_workflow_8())[ASK])
    await ask(w)
    await w.decide(BOB, Verdict.DECLINE)
    await w.tick()
    assert isinstance((await w.run()).state, Rejected)
    [(_, body)] = w.waits.posts
    assert body["decision"] == "no" and node_accepts(body, "101")
    assert EDITED not in led_to(new_workflow_8(), ASK, "No")


async def test_safety_a_test_run_of_new_workflow_8_stops_at_the_step_and_asks_nobody(w: Writes):
    deployed_with(w, ask_steps(new_workflow_8())[ASK])
    run_id = RunId("run_test")
    record = RunRecord(
        run_id, SPEC, BOB.user_id, NOW, NOW, 1, Pending(run_id, 1, None, NOW), (), None
    )
    async with w.h.db.transaction("orchestration") as uow:
        await Store().insert_run(uow, record, "portal:test")
        start = await CallBook().issue_start(uow, run_id, "test", WORKFLOW)
    w.started("101", "manual", start.nonce)
    assert await ask(w) == TEST_RUN_STOPS
    assert (await w.run()).state == Succeeded(run_id, Outcome.TEST_PASSED, ())
    assert await w.rows("SELECT 1 FROM orchestration.approval_requests") == []
