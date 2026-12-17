from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from platform_api.orchestration.approvals import (
    AlreadyRecorded,
    AnyApprover,
    ApprovalPolicy,
    ApprovalRequest,
    ApprovalStep,
    Approved,
    Decision,
    DecisionFault,
    Declined,
    Invalid,
    OneOf,
    Open,
    Recorded,
    Refusal,
    Refused,
    Verdict,
    approval_status,
    decide,
    why_not,
)
from platform_api.orchestration.runs import Pending
from platform_api.orchestration.service import NotSent, Sent, steps_view
from platform_api.orchestration.store import RunRecord
from platform_api.shared import ApprovalId, Digest, Principal, ProposalId, Role, RunId, UserId
from tests.support import SPEC

ALICE = UserId("alice")
BOB = UserId("bob")
CAROL = UserId("carol")
APPROVAL = ApprovalId("apr_1")
DIGEST = Digest("sha256:9f2c")
NOW = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
LATER = datetime(2026, 10, 20, 9, 5, tzinfo=UTC)
APPROVER = frozenset({Role.APPROVER})

ONE_STEP = ApprovalPolicy((ApprovalStep("Team approver", AnyApprover()),))
TWO_STEPS = ApprovalPolicy(
    (
        ApprovalStep("Team approver", AnyApprover()),
        ApprovalStep("Access owner", OneOf(frozenset({CAROL}))),
    )
)


def request(policy: ApprovalPolicy = ONE_STEP) -> ApprovalRequest:
    return ApprovalRequest(
        id=APPROVAL,
        run_id=RunId("run_1"),
        proposal_id=ProposalId("prp_1"),
        digest=DIGEST,
        policy=policy,
        parties=frozenset({ALICE}),
    )


def decision(
    step: int,
    by: UserId,
    verdict: Verdict = Verdict.APPROVE,
    approval_id: ApprovalId = APPROVAL,
    seen: Digest = DIGEST,
    at: datetime = NOW,
) -> Decision:
    return Decision(approval_id, step, by, verdict, seen, at)


STALE = decision(0, BOB, seen=Digest("sha256:old"))
CONFLICT_A = decision(0, BOB)
CONFLICT_B = decision(0, CAROL, Verdict.DECLINE, at=LATER)
BY_A_PARTY = decision(0, ALICE)
TWICE = (decision(0, BOB), decision(1, BOB))


def test_policy_rejects_no_steps():
    with pytest.raises(ValueError):
        ApprovalPolicy(())


@pytest.mark.parametrize(
    ("policy", "decisions", "expected"),
    [
        pytest.param(ONE_STEP, (), Open(0), id="no decisions is open at step 0"),
        pytest.param(ONE_STEP, (decision(0, BOB),), Approved((BOB,)), id="one step approved"),
        pytest.param(
            ONE_STEP,
            (decision(0, BOB, Verdict.DECLINE),),
            Declined(BOB, 0),
            id="one step declined",
        ),
        pytest.param(
            TWO_STEPS,
            (decision(0, BOB),),
            Open(1),
            id="two steps with only step 0 approved is still open",
        ),
        pytest.param(
            TWO_STEPS,
            (decision(0, BOB), decision(1, CAROL)),
            Approved((BOB, CAROL)),
            id="two steps both approved",
        ),
        pytest.param(
            TWO_STEPS,
            (decision(0, BOB), decision(1, CAROL, Verdict.DECLINE)),
            Declined(CAROL, 1),
            id="two steps declined at step 1",
        ),
        pytest.param(
            ONE_STEP,
            (decision(0, BOB, approval_id=ApprovalId("apr_other")),),
            Open(0),
            id="a decision on another approval does not count",
        ),
        pytest.param(
            ONE_STEP,
            (STALE,),
            Invalid(DecisionFault.STALE_DIGEST),
            id="a stored decision with another digest never counts",
        ),
        pytest.param(
            ONE_STEP,
            (CONFLICT_A, CONFLICT_B),
            Invalid(DecisionFault.CONFLICTING_DECISIONS),
            id="two different decisions on one step, approve first",
        ),
        pytest.param(
            ONE_STEP,
            (CONFLICT_B, CONFLICT_A),
            Invalid(DecisionFault.CONFLICTING_DECISIONS),
            id="two different decisions on one step, decline first",
        ),
        pytest.param(
            ONE_STEP,
            (CONFLICT_A, CONFLICT_A),
            Approved((BOB,)),
            id="an identical duplicate counts once",
        ),
        pytest.param(
            ONE_STEP,
            (BY_A_PARTY,),
            Invalid(DecisionFault.OWN_WORK),
            id="a decision by a party to the run never counts",
        ),
        pytest.param(
            TWO_STEPS,
            TWICE,
            Invalid(DecisionFault.SAME_PERSON_TWICE),
            id="one person on two steps never counts",
        ),
    ],
)
def test_approval_status(policy, decisions, expected):
    assert approval_status(request(policy), decisions) == expected


def approver(user: UserId) -> Principal:
    return Principal(user, APPROVER, user.title())


@pytest.mark.parametrize(
    ("policy", "decisions", "principal", "step", "verdict", "seen", "expected"),
    [
        pytest.param(
            ONE_STEP,
            (),
            approver(BOB),
            0,
            Verdict.APPROVE,
            DIGEST,
            Recorded(decision(0, BOB)),
            id="an eligible approver approves the open step",
        ),
        pytest.param(
            ONE_STEP,
            (),
            approver(BOB),
            0,
            Verdict.DECLINE,
            DIGEST,
            Recorded(decision(0, BOB, Verdict.DECLINE)),
            id="an eligible approver declines the open step",
        ),
        pytest.param(
            ONE_STEP,
            (decision(0, BOB),),
            approver(BOB),
            0,
            Verdict.APPROVE,
            DIGEST,
            AlreadyRecorded(decision(0, BOB)),
            id="the same decision again returns the recorded one",
        ),
        pytest.param(
            ONE_STEP,
            (decision(0, BOB),),
            approver(CAROL),
            0,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.NOT_OPEN),
            id="an approved request is closed",
        ),
        pytest.param(
            ONE_STEP,
            (decision(0, BOB, Verdict.DECLINE),),
            approver(CAROL),
            0,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.NOT_OPEN),
            id="a declined request is closed",
        ),
        pytest.param(
            ONE_STEP,
            (decision(0, BOB),),
            approver(BOB),
            0,
            Verdict.DECLINE,
            DIGEST,
            Refused(Refusal.NOT_OPEN),
            id="changing a verdict on a closed request is refused",
        ),
        pytest.param(
            TWO_STEPS,
            (),
            approver(CAROL),
            1,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.WRONG_STEP),
            id="step 1 before step 0",
        ),
        pytest.param(
            TWO_STEPS,
            (decision(0, BOB),),
            approver(CAROL),
            0,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.WRONG_STEP),
            id="step 0 again by someone else once step 1 is next",
        ),
        pytest.param(
            ONE_STEP,
            (),
            approver(BOB),
            5,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.WRONG_STEP),
            id="a step the policy does not have",
        ),
        pytest.param(
            ONE_STEP,
            (),
            Principal(BOB, frozenset({Role.OPERATOR}), "Bob"),
            0,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.NOT_AN_APPROVER),
            id="an operator cannot decide",
        ),
        pytest.param(
            ONE_STEP,
            (),
            approver(ALICE),
            0,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.OWN_WORK),
            id="a party to the run cannot decide",
        ),
        pytest.param(
            TWO_STEPS,
            (decision(0, CAROL),),
            approver(CAROL),
            1,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.DECIDED_EARLIER_STEP),
            id="two steps need two people",
        ),
        pytest.param(
            TWO_STEPS,
            (decision(0, BOB),),
            approver(UserId("dave")),
            1,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.NOT_ELIGIBLE),
            id="step 1 is only for carol",
        ),
        pytest.param(
            ONE_STEP,
            (),
            approver(BOB),
            0,
            Verdict.APPROVE,
            Digest("sha256:old"),
            Refused(Refusal.STALE_DIGEST),
            id="the approver saw different actions",
        ),
        pytest.param(
            ONE_STEP,
            (BY_A_PARTY,),
            approver(BOB),
            0,
            Verdict.APPROVE,
            DIGEST,
            Refused(Refusal.INVALID_DECISIONS),
            id="nobody can decide on top of invalid stored decisions",
        ),
    ],
)
def test_decide(policy, decisions, principal, step, verdict, seen, expected):
    assert decide(request(policy), decisions, principal, step, verdict, seen, NOW) == expected


DAVE = UserId("dave")


@pytest.mark.parametrize(
    ("policy", "decisions", "principal", "expected"),
    [
        pytest.param(ONE_STEP, (), approver(BOB), None, id="an approver who is no party"),
        pytest.param(ONE_STEP, (), approver(ALICE), Refusal.OWN_WORK, id="a party to the run"),
        pytest.param(
            ONE_STEP,
            (),
            Principal(BOB, frozenset({Role.OPERATOR}), "Bob"),
            Refusal.NOT_AN_APPROVER,
            id="an Operator who is not an Approver",
        ),
        pytest.param(
            ONE_STEP, (decision(0, BOB),), approver(CAROL), Refusal.NOT_OPEN, id="decided"
        ),
        pytest.param(
            ONE_STEP,
            (STALE,),
            approver(CAROL),
            Refusal.INVALID_DECISIONS,
            id="inconsistent records",
        ),
        pytest.param(
            TWO_STEPS,
            (decision(0, BOB),),
            approver(BOB),
            Refusal.DECIDED_EARLIER_STEP,
            id="the first Approver at step 2",
        ),
        pytest.param(
            TWO_STEPS, (decision(0, BOB),), approver(CAROL), None, id="the named second Approver"
        ),
        pytest.param(
            TWO_STEPS,
            (decision(0, BOB),),
            approver(DAVE),
            Refusal.NOT_ELIGIBLE,
            id="an Approver not named for step 2",
        ),
    ],
)
def test_why_not_says_why_a_person_may_not_decide_the_open_step(
    policy: ApprovalPolicy,
    decisions: tuple[Decision, ...],
    principal: Principal,
    expected: Refusal | None,
):
    assert why_not(request(policy), decisions, principal) == expected


def test_why_not_is_none_exactly_when_a_yes_on_the_open_step_would_be_recorded():
    for decisions in [(), (decision(0, BOB),)]:
        for who in (ALICE, BOB, CAROL, DAVE):
            principal = approver(who)
            status = approval_status(request(TWO_STEPS), decisions)
            assert isinstance(status, Open)
            outcome = decide(
                request(TWO_STEPS),
                decisions,
                principal,
                status.next_step,
                Verdict.APPROVE,
                DIGEST,
                NOW,
            )
            assert (why_not(request(TWO_STEPS), decisions, principal) is None) == isinstance(
                outcome, Recorded
            )


@pytest.mark.parametrize(
    ("decided", "step", "by"),
    [
        pytest.param((), 0, BOB, id="the first approver"),
        pytest.param((decision(0, BOB),), 1, CAROL, id="the second approver"),
    ],
)
def test_safety_a_decision_at_or_after_the_expiry_is_refused(
    decided: tuple[Decision, ...], step: int, by: UserId
):
    """Before the tick ends the request, a late yes is still refused, so the records never hold
    a yes the expiry outran, and a first yes never pulls the second Approver into a dead walk."""
    expiring = replace(request(TWO_STEPS), expires_at=LATER)
    for at in (LATER, LATER + timedelta(seconds=1)):
        for verdict in Verdict:
            refused = decide(expiring, decided, approver(by), step, verdict, DIGEST, at)
            assert refused == Refused(Refusal.NOT_OPEN)
    in_time = decide(expiring, decided, approver(by), step, Verdict.APPROVE, DIGEST, NOW)
    assert isinstance(in_time, Recorded)


def test_decide_stamps_the_time_it_was_given():
    result = decide(request(), (), approver(BOB), 0, Verdict.APPROVE, DIGEST, LATER)
    assert isinstance(result, Recorded)
    assert result.decision.at == LATER


def test_own_work_serializes_as_the_http_refusal():
    assert Refusal.OWN_WORK.value == "own_work"


def test_whoever_joined_a_run_in_n8n_is_a_party_and_cannot_approve_it():
    """The holder of a run started by hand in n8n, or the publisher whose version a trigger
    ran, joins the run. The request's parties come from the run, so their yes is own work."""
    dave = UserId("dave")
    pending = Pending(RunId("run_1"), 1, None, NOW)
    record = RunRecord(RunId("run_1"), SPEC, BOB, NOW, NOW, 1, pending, (), None, (dave,))
    assert record.parties == {BOB, SPEC.owner, dave}
    joined = ApprovalRequest(
        APPROVAL, RunId("run_1"), ProposalId("prp_1"), DIGEST, ONE_STEP, record.parties
    )
    assert approval_status(joined, [decision(0, dave)]) == Invalid(DecisionFault.OWN_WORK)
    assert approval_status(joined, [decision(0, CAROL)]) == Approved((CAROL,))


ON_THE_LIST = {ALICE: "Alice", BOB: "Bob", CAROL: "Carol", DAVE: "Dave"}
"""Everyone with the Approver role. Alice started the run, so they are its one party."""
TWO_ANY = ApprovalPolicy(
    (ApprovalStep("Team approver", AnyApprover()), ApprovalStep("Second approver", AnyApprover()))
)


def sent_to(
    policy: ApprovalPolicy, decisions: tuple[Decision, ...] = (), on_list=ON_THE_LIST
) -> list[list[UserId]]:
    """Who each step was sent to, by id."""
    steps = steps_view(request(policy), decisions, Sent(LATER, on_list))
    return [[person.id for person in step.sent_to] for step in steps]


def test_a_request_names_no_one_until_it_is_sent():
    [step] = steps_view(request(), ())
    assert (step.post, step.sent_to, step.sent_at) == ("waiting", [], None)


def test_a_failed_post_names_no_one_and_says_it_failed():
    [step] = steps_view(request(), (), NotSent())
    assert (step.post, step.sent_to, step.sent_at) == ("failed", [], None)


def test_one_step_is_sent_to_every_approver_but_the_runs_parties():
    [step] = steps_view(request(), (), Sent(LATER, ON_THE_LIST))
    assert (step.post, step.sent_at) == ("sent", LATER)
    assert [(p.id, p.display) for p in step.sent_to] == [
        (BOB, "Bob"),
        (CAROL, "Carol"),
        (DAVE, "Dave"),
    ]


def test_two_approvers_who_share_a_name_are_both_listed_by_id():
    bob_too = UserId("bob_2")
    [step] = steps_view(request(), (), Sent(LATER, {**ON_THE_LIST, bob_too: "Bob"}))
    assert [(p.id, p.display) for p in step.sent_to][:2] == [(BOB, "Bob"), (bob_too, "Bob")]
    after_bob = sent_to(TWO_ANY, (decision(0, BOB),), {**ON_THE_LIST, bob_too: "Bob"})
    assert after_bob[1] == [bob_too, CAROL, DAVE], "the other Bob may still say the second yes"


def test_two_steps_each_name_their_own_approvers_in_turn():
    assert sent_to(TWO_ANY) == [[BOB, CAROL, DAVE], [BOB, CAROL, DAVE]]
    after_bob = sent_to(TWO_ANY, (decision(0, BOB),))
    assert after_bob == [[BOB, CAROL, DAVE], [CAROL, DAVE]], "Bob can't say yes twice"
    assert sent_to(TWO_STEPS) == [[BOB, CAROL, DAVE], [CAROL]], "a step that names one"
    without_carol = {user: name for user, name in ON_THE_LIST.items() if user != CAROL}
    assert sent_to(TWO_STEPS, on_list=without_carol)[1] == [], "Carol lost the Approver role"


@pytest.mark.parametrize("policy", [ONE_STEP, TWO_ANY, TWO_STEPS])
def test_the_names_are_exactly_who_a_yes_on_the_open_step_would_be_recorded_for(
    policy: ApprovalPolicy,
):
    for decisions in [(), (decision(0, BOB),)][: len(policy.steps)]:
        status = approval_status(request(policy), decisions)
        assert isinstance(status, Open)
        recorded = {
            user
            for user in ON_THE_LIST
            if isinstance(
                decide(
                    request(policy),
                    decisions,
                    approver(user),
                    status.next_step,
                    Verdict.APPROVE,
                    DIGEST,
                    NOW,
                ),
                Recorded,
            )
        }
        assert set(sent_to(policy, decisions)[status.next_step]) == recorded
