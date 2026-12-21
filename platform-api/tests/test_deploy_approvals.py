"""Set-up approvals (ADR 0051, flow steps 7 to 9): the run gate's rules, a Teams card, and the
builder's set-up once approved, each job keyed by our own request id."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta

import psycopg
import pytest

from platform_api.db import Database
from platform_api.decision_card import (
    CantCount,
    DecisionCard,
    EndedUnanswered,
    GateAnswer,
    Request,
    SaidNo,
    SaidYes,
    Waiting,
    decision_card,
    line,
    own_work,
    row,
)
from platform_api.orchestration.approvals import (
    Approved,
    Closed,
    Declined,
    Ended,
    Invalid,
    Open,
    Refusal,
    Verdict,
)
from platform_api.orchestration.deploy_approvals import (
    ApprovedSetUp,
    Decided,
    DecisionRefused,
    DeployApprovals,
    DeployAsk,
    SetUpFinished,
    SetUpRequest,
    SetUpState,
    TryAgain,
)
from platform_api.orchestration.dispatch import (
    PRACTICE,
    CardNotice,
    DispatchFailure,
    Identity,
    MessageRef,
    RetryPolicy,
)
from platform_api.orchestration.people_store import People
from platform_api.shared import (
    TEAM_TIME_ZONE,
    ApprovalId,
    Digest,
    Principal,
    Role,
    SeedPerson,
    UserId,
)
from tests.conftest import PostgresUrls
from tests.support import ALICE, BOB, CAROL, said_on, stands

pytestmark = pytest.mark.anyio

DIGEST = Digest("d" * 64)
ASK = DeployAsk(
    drafted_id="dw_1",
    revision=1,
    digest=DIGEST,
    name="Release check",
    in_short="Every Monday at 9:00, it reads GitHub.",
    parties=frozenset({ALICE.user_id}),
    sent_by=ALICE.user_id,
)
PRESS = "dep_1"
"""The deploy the ask is sent for."""


@dataclass
class Channel:
    posted: list[CardNotice] = field(default_factory=list[CardNotice])
    updated: list[CardNotice] = field(default_factory=list[CardNotice])
    fails: bool = False
    while_editing: Callable[[], Awaitable[None]] | None = None
    """What happens elsewhere while a card is edited."""
    identity: Identity = PRACTICE
    """The channel in use now, which Settings may change while the platform runs (ADR 0063)."""

    async def name_now(self) -> str:
        return "CODESparks Ops"

    async def identity_now(self) -> Identity:
        return self.identity

    async def announce(self, notice: CardNotice) -> MessageRef:
        if self.fails:
            raise DispatchFailure("Teams answered 502")
        self.posted.append(notice)
        return MessageRef("CODESparks Ops", f"msg-{notice.approval_id}", self.identity)

    async def update(self, ref: MessageRef, notice: CardNotice) -> None:
        self.updated.append(notice)
        if self.while_editing is not None:
            await self.while_editing()


def card_of(state: SetUpState, since: str | None) -> DecisionCard:
    """The builder's card in short: who can't decide it, and where it stands."""
    request = state.request
    match state.status:
        case Open():
            standing = Waiting()
        case Approved():
            standing = SaidYes(line(since or ""))
        case Declined():
            standing = SaidNo()
        case Closed(how):
            standing = EndedUnanswered(line(how.value))
        case Invalid():
            standing = CantCount("Its answers can’t count.")
    asked = Request(
        asks="deploy",
        asked_at=request.created_at,
        expires_at=request.expires_at,
        needs=len(request.policy.steps),
        answers=[
            GateAnswer(state.names[d.by], d.verdict is Verdict.APPROVE, d.at, d.reason)
            for d in state.decisions
        ],
        standing=standing,
        zone=TEAM_TIME_ZONE,
    )
    parties = [state.names.get(p, p) for p in sorted(request.parties)]
    asked_by = row("asked_by", "Asked by", [own_work(parties)])
    return decision_card(line(request.name), asked_by, asked)


@dataclass
class SetUps:
    answers: list[SetUpFinished | TryAgain] = field(default_factory=list[SetUpFinished | TryAgain])
    asked: list[ApprovedSetUp] = field(default_factory=list[ApprovedSetUp])
    given_up: list[str] = field(default_factory=list[str])
    after: str | None = None
    """What came of an approved deploy that didn't go live, once the builder says so."""
    approvals: DeployApprovals | None = None

    async def set_up(self, approved: ApprovedSetUp) -> SetUpFinished | TryAgain:
        self.asked.append(approved)
        return self.answers.pop(0) if self.answers else SetUpFinished()

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None:
        self.given_up.append(detail)

    async def card(self, approval_id: ApprovalId) -> DecisionCard | None:
        assert self.approvals is not None
        state = await self.approvals.get(approval_id)
        return None if state is None else card_of(state, self.after)


@dataclass
class Lab:
    approvals: DeployApprovals
    channel: Channel
    setups: SetUps


@pytest.fixture
async def lab(db: Database) -> Lab:
    seed = [
        SeedPerson(p.user_id, f"{p.user_id}@example.test", p.display, p.roles)
        for p in (ALICE, BOB, CAROL, DAN)
    ]
    people = People(db)
    assert await people.seed_dev(seed)
    channel, setups = Channel(), SetUps()
    approvals = DeployApprovals(
        db,
        channel,
        people,
        "https://portal.example",
        TEAM_TIME_ZONE,
        RetryPolicy(delays=(timedelta(seconds=1),)),
    )
    setups.approvals = approvals
    approvals.serve(setups)
    return Lab(approvals, channel, setups)


async def test_a_sent_revision_is_posted_in_teams_with_who_can_t_decide(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()

    [notice] = lab.channel.posted
    assert notice.approval_id == request.id
    assert notice.open_url == f"https://portal.example/deploy-approvals/{request.id}"
    assert said_on(notice, "asked_by") == ["Alice can’t decide, because it is their own work."]
    state = await lab.approvals.latest("dw_1")
    assert state is not None and state.post == "sent"
    assert isinstance(state.status, Open)


async def test_the_outcome_is_never_posted_to_a_channel_other_than_the_one_that_had_the_card(
    lab: Lab,
):
    """ADR 0063, section 6: as for a run approval, the outcome goes only to the channel that
    had the request. Once another is in use, it is posted nowhere, and not tried again."""
    lab.channel.identity = Identity("teams_workflows:flow:first")
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    lab.channel.identity = Identity("teams_workflows:flow:another")
    decided = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    assert isinstance(decided, Decided)
    await lab.approvals.work_once()
    await lab.approvals.work_once()
    assert lab.channel.updated == []
    assert len(lab.setups.asked) == 1


TWO = replace(ASK, approvers=2)
"""A version that deletes or changes access asks two different Approvers (ADR 0070)."""
DAN = Principal(UserId("usr_dan"), frozenset({Role.APPROVER}), "Dan")


async def test_two_different_approvers_decide_it_one_after_the_other(lab: Lab):
    request = await lab.approvals.send(TWO, PRESS)
    assert [s.request.id for s in await lab.approvals.waiting_for(DAN)] == [request.id]

    first = await lab.approvals.decide(request.id, DAN, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()

    assert isinstance(first, Decided) and first.status == Open(1)
    assert lab.setups.asked == [], "one of two puts nothing live"
    assert lab.channel.updated == []
    assert await lab.approvals.waiting_for(DAN) == []
    assert [s.request.id for s in await lab.approvals.waiting_for(BOB)] == [request.id]
    again = await lab.approvals.decide(request.id, DAN, Verdict.APPROVE, DIGEST, None)
    assert isinstance(again, Decided) and again.repeated and again.status == Open(1)
    no = await lab.approvals.decide(request.id, DAN, Verdict.DECLINE, DIGEST, "Not needed")
    assert no == DecisionRefused(Refusal.DECIDED_EARLIER_STEP)
    own = await lab.approvals.decide(request.id, ALICE, Verdict.APPROVE, DIGEST, None)
    assert own == DecisionRefused(Refusal.OWN_WORK), "nor is a party the second"
    other = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, Digest("x"), None)
    assert other == DecisionRefused(Refusal.STALE_DIGEST), "both approve the same version"

    second = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()

    assert isinstance(second, Decided)
    assert second.status == Approved((DAN.user_id, BOB.user_id))
    assert [a.approvers for a in lab.setups.asked] == [(DAN.user_id, BOB.user_id)]
    [outcome] = lab.channel.updated
    assert stands(outcome).startswith("Approved by Dan ") and ", then by Bob " in stands(outcome)


@pytest.mark.parametrize("by_first", [True, False])
async def test_either_of_two_approvers_ends_it_with_a_no(lab: Lab, by_first: bool):
    request = await lab.approvals.send(TWO, PRESS)
    if not by_first:
        await lab.approvals.decide(request.id, DAN, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.decide(request.id, BOB, Verdict.DECLINE, DIGEST, "Not needed")
    await lab.approvals.work_once()

    assert lab.setups.asked == []
    [outcome] = lab.channel.updated
    assert outcome.card.state == "declined"
    said = "Declined by Bob " if by_first else "Approved by Dan "
    assert stands(outcome).startswith(said)
    assert "eclined by Bob " in stands(outcome)
    assert await lab.approvals.waiting_for(DAN) == []


async def test_one_yes_of_two_doesn_t_keep_a_request_from_ending(lab: Lab):
    """Each way a request ends while it waits for the second Approver. Its one yes counts for
    nothing after."""

    async def half(drafted_id: str) -> SetUpRequest:
        ask = replace(TWO, drafted_id=drafted_id)
        sent = await lab.approvals.send(ask, f"dep_{drafted_id}")
        await lab.approvals.decide(sent.id, DAN, Verdict.APPROVE, DIGEST, None)
        return sent

    replaced, pressed, discarded, ended, late = [
        await half(f"dw_{n}") for n in ("replaced", "pressed", "discarded", "ended", "late")
    ]
    await lab.approvals.replace_waiting("dw_replaced")
    await lab.approvals.send(replace(TWO, drafted_id="dw_pressed"), "dep_again")
    await lab.approvals.withdraw_waiting("dw_discarded")
    await lab.approvals.deploy_ended(ended.id)
    assert late.expires_at is not None
    await lab.approvals.work_once()
    await lab.approvals.work_once(late.expires_at + timedelta(seconds=1))

    for request, how in (
        (replaced, Ended.CANCELLED),
        (pressed, Ended.CANCELLED),
        (discarded, Ended.WITHDRAWN),
        (ended, Ended.DEPLOY_ENDED),
        (late, Ended.EXPIRED),
    ):
        state = await lab.approvals.get(request.id)
        assert state is not None and state.status == Closed(how)
        second = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
        assert second == DecisionRefused(Refusal.NOT_OPEN)
    assert lab.setups.asked == []


async def test_the_card_of_a_request_that_ended_half_approved_says_who_approved_it(lab: Lab):
    request = await lab.approvals.send(TWO, PRESS)
    await lab.approvals.work_once()
    await lab.approvals.decide(request.id, DAN, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()
    assert request.expires_at is not None
    late = request.expires_at + timedelta(seconds=1)
    await lab.approvals.work_once(late)
    await lab.approvals.work_once(late)

    outcome = lab.channel.updated[-1]
    assert outcome.card.state == "ended"
    assert "Dan approved it first" in stands(outcome) and "expired" in stands(outcome)


async def test_a_request_that_came_to_need_a_second_approver_keeps_the_yes_it_has(
    lab: Lab, db: Database
):
    """The risk is worked out again right before the version moves (ADR 0070, section 4)."""
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    await lab.approvals.decide(request.id, DAN, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()

    await lab.approvals.ask_more(request.id, 2)
    await lab.approvals.ask_more(request.id, 2)
    await lab.approvals.ask_more(request.id, 1)
    await lab.approvals.work_once()

    state = await lab.approvals.get(request.id)
    assert state is not None and state.status == Open(1)
    first, again = lab.channel.posted
    assert stands(first) == ""
    assert stands(again).startswith("Dan approved it first")
    assert [s.request.id for s in await lab.approvals.waiting_for(BOB)] == [request.id]
    await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()
    assert [a.approvers for a in lab.setups.asked] == [(DAN.user_id,), (DAN.user_id, BOB.user_id)]


async def test_a_request_that_ended_asks_nobody_more(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.decide(request.id, BOB, Verdict.DECLINE, DIGEST, "Not needed")

    await lab.approvals.ask_more(request.id, 2)

    state = await lab.approvals.get(request.id)
    assert state is not None and state.status == Declined(BOB.user_id, 0)


async def test_who_could_approve_leaves_out_its_parties_and_everyone_else(lab: Lab):
    assert await lab.approvals.could_approve([ALICE.user_id]) == ("Bob", "Dan")
    assert await lab.approvals.could_approve([ALICE.user_id, BOB.user_id]) == ("Dan",)


async def test_only_an_approver_who_may_decide_it_sees_it_waiting_for_them(lab: Lab):
    """Needs you and the Teams button count the set-up approvals each person may decide."""
    request = await lab.approvals.send(ASK, PRESS)

    assert [s.request.id for s in await lab.approvals.waiting_for(BOB)] == [request.id]
    assert await lab.approvals.waiting_for(ALICE) == [], "a party never may"
    assert await lab.approvals.waiting_for(CAROL) == [], "nor someone who is no Approver"
    await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    assert await lab.approvals.waiting_for(BOB) == []


async def test_sending_a_press_s_request_again_answers_it_as_it_was_sent(lab: Lab):
    """Whether it waits, is decided or has ended, and whatever the parties work out to now."""
    first = await lab.approvals.send(ASK, PRESS)
    later = DeployAsk(**{**ASK.__dict__, "parties": ASK.parties | {BOB.user_id}})

    assert await lab.approvals.send(later, PRESS) == first
    await lab.approvals.decide(first.id, BOB, Verdict.APPROVE, DIGEST, None)
    assert await lab.approvals.send(ASK, PRESS) == first
    state = await lab.approvals.get(first.id)
    assert state is not None and state.status == Approved((BOB.user_id,))

    second = await lab.approvals.send(ASK, "dep_2")
    await lab.approvals.withdraw_waiting("dw_1")
    again = await lab.approvals.send(ASK, "dep_2")
    assert (again.id, again.ended) == (second.id, Ended.WITHDRAWN)


async def test_a_new_press_of_the_same_revision_replaces_the_request_that_waits(lab: Lab):
    first = await lab.approvals.send(ASK, PRESS)
    second = await lab.approvals.send(ASK, "dep_2")

    assert second.id != first.id
    assert [s.request.id for s in await lab.approvals.waiting_for(BOB)] == [second.id]


@pytest.mark.parametrize(
    ("who", "refusal"),
    [(ALICE, Refusal.OWN_WORK), (CAROL, Refusal.NOT_AN_APPROVER)],
)
async def test_a_party_or_someone_who_is_not_an_approver_can_t_decide(
    lab: Lab, who: Principal, refusal: Refusal
):
    request = await lab.approvals.send(ASK, PRESS)

    decided = await lab.approvals.decide(request.id, who, Verdict.APPROVE, DIGEST, None)

    assert decided == DecisionRefused(refusal)


async def test_an_approver_who_loses_the_role_after_opening_the_request_can_t_decide_it(
    lab: Lab, db: Database
):
    """Planner plan step 1: the decision is judged on the roles at the moment it is sent, not on
    those the page read when it opened."""
    request = await lab.approvals.send(ASK, PRESS)
    assert [s.request.id for s in await lab.approvals.waiting_for(BOB)] == [request.id]
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_approver = false WHERE id = %s", (BOB.user_id,)
        )

    decided = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)

    assert decided == DecisionRefused(Refusal.NOT_AN_APPROVER)


async def test_a_yes_on_another_digest_is_refused(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)

    decided = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, Digest("x"), None)

    assert decided == DecisionRefused(Refusal.STALE_DIGEST)


async def test_one_approver_s_yes_sets_the_approved_digest_up_and_shows_it_in_teams(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)

    decided = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()

    assert isinstance(decided, Decided) and decided.status == Approved((BOB.user_id,))
    [asked] = lab.setups.asked
    assert (asked.approval_id, asked.digest, asked.approvers) == (
        request.id,
        DIGEST,
        (BOB.user_id,),
    )
    [outcome] = lab.channel.updated
    assert stands(outcome).startswith("Approved by Bob ")
    state = await lab.approvals.latest("dw_1")
    assert state is not None and state.set_up == "done"


async def test_a_deploy_that_ends_off_while_its_card_is_edited_still_says_nothing_went_live(
    lab: Lab,
):
    """The Fable review of walk 4's fixes, minor 4: the builder asked for the card again while
    the worker edited it with what it had read before, and the worker's done undid the ask."""
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    ended = "The test run stopped, so it never went live. The workflow stays as it was."

    async def the_test_fails() -> None:
        lab.channel.while_editing = None
        lab.setups.after = ended
        await lab.approvals.deploy_ended(request.id)

    lab.channel.while_editing = the_test_fails
    await lab.approvals.work_once()
    await lab.approvals.work_once()

    before, after = lab.channel.updated
    assert ended not in stands(before)
    assert stands(after).endswith(ended)


async def test_a_decline_keeps_its_reason_and_sets_nothing_up(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)

    await lab.approvals.decide(request.id, BOB, Verdict.DECLINE, DIGEST, "Not needed")
    await lab.approvals.work_once()

    assert lab.setups.asked == []
    [outcome] = lab.channel.updated
    assert stands(outcome).startswith("Declined by Bob ")
    assert "Not needed" in stands(outcome) and stands(outcome).endswith("Nothing went live.")
    state = await lab.approvals.latest("dw_1")
    assert state is not None and state.status == Declined(BOB.user_id, 0)


@pytest.mark.parametrize("earlier", ["Too risky without a yes", "Too risky without approval"])
async def test_a_reason_recorded_in_the_earlier_words_reads_in_today_s(
    lab: Lab, postgres: PostgresUrls, earlier: str
):
    """The team lead's rules of 25 Nov and 3 Dec: a decline recorded in earlier words reads as
    "Too risky as it is", in Teams and on the page. Decisions are append-only, so only the owner
    can put the earlier words in."""
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.decide(request.id, BOB, Verdict.DECLINE, DIGEST, "Not needed")
    with psycopg.connect(postgres.owner, autocommit=True) as conn:
        conn.execute("UPDATE orchestration.setup_decisions SET reason = %s", (earlier,))
    await lab.approvals.work_once()

    [outcome] = lab.channel.updated
    assert "Too risky as it is" in stands(outcome)


async def test_a_new_revision_replaces_a_request_that_still_waits(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()

    await lab.approvals.replace_waiting("dw_1")
    decided = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()

    assert decided == DecisionRefused(Refusal.NOT_OPEN)
    assert [o.card.state for o in lab.channel.updated] == ["ended"]
    assert lab.setups.asked == []


async def test_a_discarded_draft_withdraws_its_request_and_leaves_a_decided_one_alone(lab: Lab):
    waiting = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()

    await lab.approvals.withdraw_waiting("dw_1")
    decided = await lab.approvals.decide(waiting.id, BOB, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()

    assert decided == DecisionRefused(Refusal.NOT_OPEN)
    state = await lab.approvals.get(waiting.id)
    assert state is not None and state.status == Closed(Ended.WITHDRAWN)
    assert [o.card.state for o in lab.channel.updated] == ["ended"]
    assert lab.setups.asked == []
    other = await lab.approvals.send(DeployAsk(**{**ASK.__dict__, "drafted_id": "dw_2"}), "dep_2")
    await lab.approvals.decide(other.id, BOB, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.withdraw_waiting("dw_2")
    after = await lab.approvals.get(other.id)
    assert after is not None and after.status == Approved((BOB.user_id,))


async def test_sending_another_revision_replaces_the_one_that_waits(lab: Lab):
    first = await lab.approvals.send(ASK, PRESS)
    second = await lab.approvals.send(
        DeployAsk(**{**ASK.__dict__, "revision": 2, "digest": Digest("e" * 64)}), "dep_2"
    )

    state = await lab.approvals.get(first.id)
    assert second.id != first.id
    assert state is not None and isinstance(state.status, Closed)


async def test_a_request_nobody_answers_in_two_working_days_expires(lab: Lab, db: Database):
    request = await lab.approvals.send(ASK, PRESS)
    assert request.expires_at is not None

    await lab.approvals.work_once(request.expires_at + timedelta(seconds=1))

    state = await lab.approvals.get(request.id)
    assert state is not None and isinstance(state.status, Closed)
    decided = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    assert decided == DecisionRefused(Refusal.NOT_OPEN)


async def test_a_set_up_n8n_did_not_take_is_tried_again_then_given_up_and_can_be_asked_again(
    lab: Lab, db: Database
):
    lab.setups.answers = [TryAgain("n8n answered 503"), TryAgain("n8n answered 503")]
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)

    await lab.approvals.work_once()
    await lab.approvals.work_once(db.clock() + timedelta(seconds=5))

    assert lab.setups.given_up == ["n8n answered 503"]
    state = await lab.approvals.latest("dw_1")
    assert state is not None and state.set_up == "failed"
    assert await lab.approvals.set_up_again(request.id)
    await lab.approvals.work_once(db.clock() + timedelta(seconds=10))
    state = await lab.approvals.latest("dw_1")
    assert state is not None and state.set_up == "done"


async def test_a_post_teams_did_not_take_shows_as_failed(lab: Lab, db: Database):
    lab.channel.fails = True
    await lab.approvals.send(ASK, PRESS)

    await lab.approvals.work_once()
    await lab.approvals.work_once(db.clock() + timedelta(seconds=5))

    state = await lab.approvals.latest("dw_1")
    assert state is not None and state.post == "failed"


async def test_deploy_request_with_lost_reply_is_not_posted_twice(
    lab: Lab, db: Database, monkeypatch: pytest.MonkeyPatch
):
    from platform_api.orchestration.dispatch import DeliveryUnconfirmed

    posted = []

    async def accepted(notice):
        posted.append(notice.approval_id)
        raise DeliveryUnconfirmed("Teams did not answer")

    monkeypatch.setattr(lab.channel, "announce", accepted)
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    await lab.approvals.work_once(db.clock() + timedelta(minutes=2))
    state = await lab.approvals.latest("dw_1")
    assert state is not None and state.post == "unconfirmed"
    assert posted == [request.id]
