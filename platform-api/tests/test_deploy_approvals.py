"""Set-up approvals (ADR 0051, flow steps 7 to 9): the run gate's rules, a Teams card, and the
builder's set-up once approved, each job keyed by our own request id."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta

import psycopg
import pytest

from platform_api.db import Database, json
from platform_api.orchestration.approvals import (
    ApprovalPolicy,
    Approved,
    Closed,
    Declined,
    Ended,
    Open,
    Refusal,
    Verdict,
)
from platform_api.orchestration.deploy_approvals import (
    STEPS,
    ApprovedSetUp,
    Decided,
    DecisionRefused,
    DeployApprovals,
    DeployAsk,
    SetUpFinished,
    TryAgain,
)
from platform_api.orchestration.dispatch import (
    PRACTICE,
    ApprovalOutcome,
    DispatchFailure,
    Identity,
    MessageRef,
    RetryPolicy,
    SetUpNotice,
)
from platform_api.orchestration.people_store import People
from platform_api.shared import TEAM_TIME_ZONE, ApprovalId, Digest, Principal, SeedPerson
from tests.conftest import PostgresUrls
from tests.support import ALICE, BOB, CAROL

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
    posted: list[SetUpNotice] = field(default_factory=list[SetUpNotice])
    updated: list[ApprovalOutcome] = field(default_factory=list[ApprovalOutcome])
    fails: bool = False
    while_editing: Callable[[], Awaitable[None]] | None = None
    """What happens elsewhere while a card is edited."""
    identity: Identity = PRACTICE
    """The channel in use now, which Settings may change while the platform runs (ADR 0063)."""

    async def identity_now(self) -> Identity:
        return self.identity

    async def announce_set_up(self, notice: SetUpNotice) -> MessageRef:
        if self.fails:
            raise DispatchFailure("Teams answered 502")
        self.posted.append(notice)
        return MessageRef("CODESparks Ops", f"msg-{notice.approval_id}", self.identity)

    async def update(self, ref: MessageRef, outcome: ApprovalOutcome) -> None:
        self.updated.append(outcome)
        if self.while_editing is not None:
            await self.while_editing()


@dataclass
class SetUps:
    answers: list[SetUpFinished | TryAgain] = field(default_factory=list[SetUpFinished | TryAgain])
    asked: list[ApprovedSetUp] = field(default_factory=list[ApprovedSetUp])
    given_up: list[str] = field(default_factory=list[str])
    after: str | None = None
    """What came of an approved deploy that didn't go live, once the builder says so."""

    async def set_up(self, approved: ApprovedSetUp) -> SetUpFinished | TryAgain:
        self.asked.append(approved)
        return self.answers.pop(0) if self.answers else SetUpFinished()

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None:
        self.given_up.append(detail)

    async def after_yes(self, approval_id: ApprovalId) -> str | None:
        return self.after


@dataclass
class Lab:
    approvals: DeployApprovals
    channel: Channel
    setups: SetUps


@pytest.fixture
async def lab(db: Database) -> Lab:
    seed = [
        SeedPerson(p.user_id, f"{p.user_id}@example.test", p.display, p.roles)
        for p in (ALICE, BOB, CAROL)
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
    approvals.serve(setups)
    return Lab(approvals, channel, setups)


async def test_a_sent_revision_is_posted_in_teams_with_who_can_t_decide(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()

    [notice] = lab.channel.posted
    assert notice.approval_id == request.id
    assert notice.open_url == f"https://portal.example/deploy-approvals/{request.id}"
    assert (notice.sent_by, notice.not_deciding) == ("Alice", ("Alice",))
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


async def test_a_waiting_request_for_two_approvers_is_replaced_by_one_for_one(
    lab: Lab, db: Database
):
    """A request sent before 3 Dec 2026 for two Approvers, one after the other, never answers a
    new send: one Approver decides a deploy (ADR 0061, the team lead's answer 2)."""
    old = await lab.approvals.send(ASK, PRESS)
    async with db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.setup_requests SET policy = %s WHERE approval_id = %s",
            (json([{"label": "First Approver"}, {"label": "Second Approver"}]), old.id),
        )

    new = await lab.approvals.send(ASK, "dep_2")

    assert new.id != old.id and new.policy == ApprovalPolicy(STEPS)
    gone = await lab.approvals.get(old.id)
    assert gone is not None and gone.request.ended is Ended.CANCELLED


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
    assert (outcome.verdict, outcome.by) == ("approved", ("Bob",))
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
        await lab.approvals.show_outcome_again(request.id)

    lab.channel.while_editing = the_test_fails
    await lab.approvals.work_once()
    await lab.approvals.work_once()

    assert [outcome.after for outcome in lab.channel.updated] == [None, ended]


async def test_a_decline_keeps_its_reason_and_sets_nothing_up(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)

    await lab.approvals.decide(request.id, BOB, Verdict.DECLINE, DIGEST, "Not needed")
    await lab.approvals.work_once()

    assert lab.setups.asked == []
    [outcome] = lab.channel.updated
    assert (outcome.verdict, outcome.reason, outcome.nothing) == (
        "declined",
        "Not needed",
        "Nothing went live.",
    )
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
    assert outcome.reason == "Too risky as it is"


async def test_a_new_revision_replaces_a_request_that_still_waits(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()

    await lab.approvals.replace_waiting("dw_1")
    decided = await lab.approvals.decide(request.id, BOB, Verdict.APPROVE, DIGEST, None)
    await lab.approvals.work_once()

    assert decided == DecisionRefused(Refusal.NOT_OPEN)
    assert [o.verdict for o in lab.channel.updated] == ["replaced"]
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
    assert [o.verdict for o in lab.channel.updated] == ["withdrawn"]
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
