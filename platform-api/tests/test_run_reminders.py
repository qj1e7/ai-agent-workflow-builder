"""A run's request that nobody answered reminds its Approvers (ADR 0076, steps 4 and 5). The run
asks on Tuesday 3 November 2026 at 10:14, Singapore time, so its reminders are due on Tuesday at
14:14 and on Wednesday at 15:14, and it ends on Thursday at 10:14."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from platform_api.auth import DEV_PEOPLE
from platform_api.decision_card import DecisionLine
from platform_api.monitoring.events import (
    ApprovalAdminsTold,
    ApprovalReminded,
    ApprovalReminderFailed,
)
from platform_api.orchestration.approvals import Verdict
from platform_api.orchestration.dispatch import CardNotice, DispatchFailure, MessageRef
from platform_api.orchestration.nobody_answers import NobodyAnswers
from platform_api.orchestration.people import Person
from platform_api.orchestration.people_store import People
from platform_api.orchestration.reminders import Due, Reminders, Wait
from platform_api.orchestration.runs import AwaitingApproval, Expired, Rejected
from platform_api.orchestration.teams import OPEN_IN
from platform_api.shared import (
    TEAM_TIME_ZONE,
    ApprovalId,
    N8nExecutionId,
    Principal,
    Role,
    RunId,
    SeedPerson,
    UserId,
)
from platform_api.wire import ApproverRef
from tests.conftest import PostgresUrls
from tests.support import ALICE, BOB, CAROL, SPEC, stood
from tests.test_home import TWO_STEPS
from tests.test_orchestrator import (
    ASK_APPROVAL,
    RUN_AGENTS,
    Harness,
    open_harness,
)
from tests.test_teams_announce import RecordingChannel, digest_of, orchestrator_for, through

pytestmark = pytest.mark.anyio

DAN = Principal(UserId("dan"), frozenset({Role.APPROVER}), "Dan")
TICK = timedelta(seconds=5)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    """A time in November 2026, Singapore time. The 3rd is a Tuesday."""
    return datetime(2026, 11, day, hour, minute, tzinfo=TEAM_TIME_ZONE)


FIRST, LAST, ENDS = at(3, 14, 14), at(4, 15, 14), at(5, 10, 14)


class Teams(RecordingChannel):
    """A real channel in which each post can be held back, as a slow Teams holds one."""

    def __init__(self) -> None:
        super().__init__()
        self.held: asyncio.Event | None = None
        self.posting = asyncio.Event()

    async def announce(self, notice: CardNotice) -> MessageRef:
        ref = await super().announce(notice)
        self.posting.set()
        if self.held is not None:
            await self.held.wait()
        return ref

    @property
    def reminders(self) -> list[list[str]]:
        """What each reminder says above its request's card, in the order they went."""
        return [[said(one) for one in n.reminder] for n in self.announced if n.reminder]


def said(one: DecisionLine) -> str:
    return "".join(piece.text for piece in one)


@pytest.fixture
async def teams() -> Teams:
    return Teams()


@pytest.fixture
async def h(postgres: PostgresUrls, teams: Teams) -> AsyncIterator[Harness]:
    async with open_harness(postgres) as harness:
        dan = SeedPerson(DAN.user_id, "dan@example.test", DAN.display, DAN.roles)
        assert await People(harness.db).seed_dev((*DEV_PEOPLE, dan))
        through(harness, teams)
        yield harness


async def asked(h: Harness, two: bool = False) -> tuple[RunId, ApprovalId]:
    """Alice's run, waiting at Ask an Approver with its card posted."""
    spec = replace(SPEC, approval_policy=TWO_STEPS) if two else SPEC
    run_id = (await h.orchestrator.start_run(spec, ALICE, "key-1")).run_id
    await h.orchestrator.tick()
    execution = N8nExecutionId("41")
    await h.orchestrator.on_step(run_id, RUN_AGENTS, execution)
    await h.orchestrator.on_step(run_id, ASK_APPROVAL, execution)
    await h.orchestrator.tick()
    state = await h.state(run_id)
    assert isinstance(state, AwaitingApproval)
    return run_id, state.approval_id


async def go_to(h: Harness, when: datetime) -> None:
    """The platform's check runs at `when`, and again five seconds later."""
    h.clock["now"] = when
    await h.orchestrator.tick()
    h.advance(TICK)
    await h.orchestrator.tick()


async def run_until(h: Harness, until: datetime) -> None:
    """The platform's check, every quarter of an hour until `until`."""
    while h.clock["now"] < until:
        await go_to(h, min(h.clock["now"] + timedelta(minutes=15), until))


async def answer(h: Harness, approval_id: ApprovalId, who: Principal, verdict: Verdict) -> None:
    step = 0 if who == BOB else 1
    await h.orchestrator.decide(approval_id, who, step, verdict, await digest_of(h, approval_id))


async def approver(h: Harness, who: str, on: bool) -> None:
    async with h.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_approver = %s WHERE id = %s", (on, who)
        )


async def test_a_request_nobody_answers_reminds_twice_and_then_ends(h: Harness, teams: Teams):
    run_id, approval_id = await asked(h)

    await run_until(h, ENDS + timedelta(days=1))

    assert teams.reminders == [
        ["Still waiting for an Approver.", "Bob or Dan can decide it."],
        [
            "Still waiting for an Approver. This ends tomorrow at 10:14.",
            "Bob or Dan can decide it.",
        ],
    ], "never Alice, whose own work it is"
    request, *again = teams.announced
    assert [n.card for n in again] == [request.card] * 2, "the request's own card"
    assert {n.open_url for n in again} == {request.open_url}
    assert isinstance(await h.state(run_id), Expired)
    events = [e for e in await h.log.read_after(run_id, 0) if isinstance(e, ApprovalReminded)]
    assert [e.summary for e in events] == [
        "Reminded Bob and Dan that the approval request still waits."
    ] * 2
    assert [p.id for p in events[0].data.sent_to] == ["bob", "dan"]
    assert events[0].data.channel == "CODESparks Ops"
    assert [FIRST <= events[0].ts < FIRST + timedelta(minutes=16), events[1].ts > LAST] == [
        True
    ] * 2
    assert events[0].data.approval_id == approval_id


@pytest.mark.parametrize("verdict", [Verdict.APPROVE, Verdict.DECLINE])
async def test_an_answer_before_the_reminder_is_due_stops_both(
    h: Harness, teams: Teams, verdict: Verdict
):
    _, approval_id = await asked(h)
    h.clock["now"] = FIRST - timedelta(minutes=1)
    await answer(h, approval_id, BOB, verdict)

    await run_until(h, ENDS)

    assert teams.reminders == []


async def test_an_answer_after_the_reminder_was_queued_still_stops_it(h: Harness, teams: Teams):
    """The second Approver of two: the first yes ends the first step's wait, not the run's."""
    _, approval_id = await asked(h, two=True)
    h.clock["now"] = FIRST
    await h.orchestrator.tick()
    await answer(h, approval_id, BOB, Verdict.APPROVE)
    h.advance(TICK)
    await h.orchestrator.tick()

    assert teams.reminders == []


async def test_a_workflow_deleted_while_its_request_waits_reminds_nobody(h: Harness, teams: Teams):
    await asked(h)
    h.clock["now"] = FIRST
    await h.orchestrator.tick()
    assert await h.orchestrator.cancel_for_deleted(SPEC.use_case_id) == 1

    await run_until(h, ENDS)

    assert teams.reminders == []


async def test_the_second_step_is_reminded_from_when_it_began_without_who_approved_first(
    h: Harness, teams: Teams
):
    _, approval_id = await asked(h, two=True)
    h.clock["now"] = at(3, 13)
    await answer(h, approval_id, BOB, Verdict.APPROVE)

    await run_until(h, at(3, 16, 55))
    assert teams.reminders == [], "nothing at 14:14, when the first step's would have gone"
    await run_until(h, ENDS)

    assert teams.reminders == [
        ["Still waiting for an Approver.", "Dan can decide it."],
        ["Still waiting for an Approver. This ends tomorrow at 10:14.", "Dan can decide it."],
    ]


async def test_a_second_step_that_begins_in_the_last_four_working_hours_gets_none(
    h: Harness, teams: Teams
):
    _, approval_id = await asked(h, two=True)
    await run_until(h, at(4, 16))
    before = len(teams.reminders)
    await answer(h, approval_id, BOB, Verdict.APPROVE)

    await run_until(h, ENDS)

    assert (before, len(teams.reminders)) == (2, 2)


async def test_two_copies_of_the_platform_send_it_once(h: Harness, teams: Teams):
    await asked(h)
    copies = [h.orchestrator, orchestrator_for(h, teams)]
    for when in (FIRST, LAST):
        h.clock["now"] = when
        for _ in range(4):
            await asyncio.gather(*(copy.tick() for copy in copies))
            h.advance(TICK)

    assert len(teams.reminders) == 2


async def test_a_platform_back_after_both_were_due_sends_only_the_last(h: Harness, teams: Teams):
    await asked(h)

    await go_to(h, at(4, 16))
    await run_until(h, at(4, 18))

    assert teams.reminders == [
        [
            "Still waiting for an Approver. This ends tomorrow at 10:14.",
            "Bob or Dan can decide it.",
        ]
    ]


@pytest.mark.parametrize(("before", "sent"), [(2, 1), (59, 1), (61, 2)])
async def test_a_first_one_that_would_go_within_an_hour_of_the_last_is_skipped(
    h: Harness, teams: Teams, before: int, sent: int
):
    """The platform comes back this many minutes before the last one is due."""
    await asked(h)

    await go_to(h, LAST - timedelta(minutes=before))
    assert len(teams.reminders) == sent - 1
    await run_until(h, at(4, 18))

    assert len(teams.reminders) == sent
    assert teams.reminders[-1][0] == "Still waiting for an Approver. This ends tomorrow at 10:14."


async def test_two_copies_that_check_at_the_same_moment_queue_it_once(h: Harness):
    """The second copy waits for the first one's check, then finds the reminder taken."""
    bob = ApproverRef(id=BOB.user_id, display=BOB.display)
    wait = Wait(ApprovalId("apr_1"), 0, at(3, 10, 14), ENDS, (bob,))
    reminders = Reminders(TEAM_TIME_ZONE)
    async with h.db.transaction("orchestration") as uow:
        assert await reminders.due(uow, [wait], at(3, 11)) == []

    async def other_copy() -> list[Due]:
        async with h.db.transaction("orchestration") as uow:
            return await reminders.due(uow, [wait], FIRST)

    async with h.db.transaction("orchestration") as uow:
        assert await reminders.due(uow, [wait], FIRST) == [Due(wait.approval_id, 0, "first")]
        other = asyncio.create_task(other_copy())
        await asyncio.wait([other], timeout=0.3)
        assert not other.done()

    assert await asyncio.wait_for(other, 10) == []


async def test_one_that_is_late_waits_for_working_hours(h: Harness, teams: Teams):
    await asked(h)

    await run_until(h, at(3, 14))
    h.clock["now"] = at(3, 19)
    await run_until(h, at(4, 8, 55))
    assert teams.reminders == [], "nobody is reminded in the evening or at night"
    await go_to(h, at(4, 9))

    assert len(teams.reminders) == 1


async def test_one_queued_as_the_day_ends_goes_the_next_morning(h: Harness, teams: Teams):
    await asked(h)
    h.clock["now"] = at(3, 17, 59) + timedelta(seconds=58)
    await h.orchestrator.tick()

    await run_until(h, at(4, 8, 55))
    assert teams.reminders == []
    await go_to(h, at(4, 9))

    assert len(teams.reminders) == 1


async def test_a_restart_in_the_middle_of_a_send_may_repeat_it_and_changes_nothing_else(
    h: Harness, teams: Teams
):
    run_id, approval_id = await asked(h)
    h.clock["now"] = FIRST
    await h.orchestrator.tick()
    teams.held, teams.posting = asyncio.Event(), asyncio.Event()
    h.advance(TICK)
    sending = asyncio.create_task(h.orchestrator.tick())
    await asyncio.wait_for(teams.posting.wait(), 10)
    sending.cancel()
    await asyncio.gather(sending, return_exceptions=True)
    teams.held = None

    restarted = orchestrator_for(h, teams)
    for _ in range(30):
        h.advance(TICK)
        await restarted.tick()

    assert len(teams.reminders) == 2, "Teams took it twice"
    assert (await h.kinds(run_id)).count("approval_reminded") == 1
    state = await h.state(run_id)
    assert isinstance(state, AwaitingApproval) and state.approval_id == approval_id


async def test_an_answer_never_waits_while_teams_is_slow(h: Harness, teams: Teams):
    run_id, approval_id = await asked(h)
    h.clock["now"] = FIRST
    await h.orchestrator.tick()
    teams.held, teams.posting = asyncio.Event(), asyncio.Event()
    h.advance(TICK)
    sending = asyncio.create_task(h.orchestrator.tick())
    await asyncio.wait_for(teams.posting.wait(), 10)

    await asyncio.wait_for(answer(h, approval_id, BOB, Verdict.DECLINE), 5)

    assert not sending.done()
    assert isinstance(await h.state(run_id), Rejected)
    teams.held.set()
    await sending


async def test_the_other_messages_never_wait_while_teams_is_slow(h: Harness, teams: Teams):
    """The outcome card goes while the reminder still waits for Teams."""
    _, approval_id = await asked(h)
    h.clock["now"] = FIRST
    await h.orchestrator.tick()
    teams.held, teams.posting = asyncio.Event(), asyncio.Event()
    h.advance(TICK)
    stop = asyncio.Event()
    working = asyncio.create_task(h.orchestrator.run_forever(stop))
    await asyncio.wait_for(teams.posting.wait(), 10)

    await answer(h, approval_id, BOB, Verdict.DECLINE)
    h.orchestrator.nudge()
    try:
        async with asyncio.timeout(5):
            while not teams.updated:
                await asyncio.sleep(0.01)
    finally:
        teams.held.set()
        stop.set()
        h.orchestrator.nudge()
        await asyncio.wait_for(working, 10)


async def test_it_names_whoever_is_an_approver_as_it_goes(h: Harness, teams: Teams):
    await asked(h)
    await approver(h, "carol", True)
    await approver(h, "dan", False)

    await go_to(h, FIRST)

    assert teams.reminders == [["Still waiting for an Approver.", "Bob or Carol can decide it."]]


NOBODY_ELSE = "Nobody else can approve this. Ask an Admin to add an Approver."
THE_ADMINS = "The Admins are Alice and Bob."
NOBODY_LEFT = "Nobody else can approve it, so the Admins were told: Alice and Bob."


async def test_a_run_nobody_may_approve_tells_the_admins_at_once(h: Harness, teams: Teams):
    """It waits, so an Approver added in time can still answer."""
    await approver(h, "bob", False)
    await approver(h, "dan", False)
    run_id, approval_id = await asked(h)

    (request,) = teams.announced
    assert [said(one) for one in request.first] == [NOBODY_ELSE, THE_ADMINS]
    assert not request.reminder, "the request's own card, not a reminder"
    (told,) = [e for e in await h.log.read_after(run_id, 0) if isinstance(e, ApprovalAdminsTold)]
    assert told.summary == NOBODY_LEFT
    assert [p.id for p in told.data.admins] == ["alice", "bob"]

    await approver(h, "dan", True)
    await h.orchestrator.decide(
        approval_id, DAN, 0, Verdict.APPROVE, await digest_of(h, approval_id)
    )
    assert not isinstance(await h.state(run_id), AwaitingApproval)


async def test_a_run_that_needs_two_tells_the_admins_when_only_one_may_approve(
    h: Harness, teams: Teams
):
    await approver(h, "dan", False)
    await asked(h, two=True)

    (request,) = teams.announced
    assert [said(one) for one in request.first] == [
        "This needs two Approvers, and only Bob can approve it. Ask an Admin to add an Approver.",
        THE_ADMINS,
    ]
    await go_to(h, FIRST)
    assert teams.reminders == [
        [
            "Still waiting for an Approver.",
            "Bob can decide it.",
            "This needs two Approvers, and only Bob can approve it."
            " Ask an Admin to add an Approver.",
            THE_ADMINS,
        ]
    ]


async def test_the_next_reminder_goes_to_the_admins_once_nobody_is_left(h: Harness, teams: Teams):
    run_id, approval_id = await asked(h)
    assert teams.announced[0].first == ()
    await approver(h, "bob", False)
    await approver(h, "dan", False)

    await go_to(h, FIRST)

    assert teams.reminders == [["Still waiting for an Approver.", NOBODY_ELSE, THE_ADMINS]]
    (told,) = [e for e in await h.log.read_after(run_id, 0) if isinstance(e, ApprovalAdminsTold)]
    assert (told.summary, [p.id for p in told.data.admins]) == (NOBODY_LEFT, ["alice", "bob"])
    assert "approval_reminded" not in await h.kinds(run_id)

    await approver(h, "carol", True)
    await go_to(h, LAST)
    assert teams.reminders[1][1:] == ["Carol can decide it."]
    carol = replace(CAROL, roles=frozenset({Role.APPROVER}))
    await h.orchestrator.decide(
        approval_id, carol, 0, Verdict.APPROVE, await digest_of(h, approval_id)
    )
    assert not isinstance(await h.state(run_id), AwaitingApproval)


async def test_one_teams_never_takes_is_tried_until_the_next_is_due_and_logged(
    h: Harness, teams: Teams
):
    run_id, _ = await asked(h)
    teams.breaks_with = DispatchFailure("Teams answered 502")
    await run_until(h, LAST - timedelta(minutes=1))
    assert teams.reminders == []
    teams.breaks_with = None

    await run_until(h, ENDS)

    assert [first for first, _ in teams.reminders] == [
        "Still waiting for an Approver. This ends tomorrow at 10:14."
    ], "the two never go together"
    failed = [e for e in await h.log.read_after(run_id, 0) if isinstance(e, ApprovalReminderFailed)]
    assert [e.summary for e in failed] == [
        "The reminder to Bob and Dan could not be posted to Teams."
    ]
    assert failed[0].data.message == "Teams answered 502"


async def test_one_teams_takes_on_a_later_try_goes_once(h: Harness, teams: Teams):
    await asked(h)
    h.clock["now"] = FIRST
    await h.orchestrator.tick()
    teams.down_for = 7
    await run_until(h, at(3, 18))

    assert len(teams.reminders) == 1


async def test_the_practice_copy_keeps_a_reminder_beside_the_card_that_asked(h: Harness):
    h.orchestrator = h.new_orchestrator()
    run_id, approval_id = await asked(h)
    await go_to(h, FIRST)

    asked_card, reminder = await h.teams.messages()
    assert (asked_card.approval_id, reminder.approval_id) == (approval_id, None)
    assert (reminder.run_id, reminder.link) == (run_id, f"/approvals/{approval_id}")
    assert reminder.card is not None and asked_card.card is not None
    why, who, *rest = reminder.card.as_json()["body"]
    assert "".join(r["text"] for r in why["inlines"]) == "Still waiting for an Approver."
    assert "".join(r["text"] for r in who["inlines"]) == "Bob or Dan can decide it."
    assert rest == asked_card.card.as_json()["body"]
    assert [a.title for a in reminder.card.actions] == [OPEN_IN], "nothing on it decides"

    h.orchestrator = h.new_orchestrator()
    await answer(h, approval_id, BOB, Verdict.DECLINE)
    await h.orchestrator.tick()
    asked_card, _ = await h.teams.messages()
    assert asked_card.card is not None
    stands = stood(asked_card.card.as_json())
    assert "".join(r["text"] for r in stands["inlines"]).startswith("Declined by Bob at 14:14")


async def backup(h: Harness, who: str, on: bool = True) -> None:
    await NobodyAnswers(h.db).set_backup(ALICE, who, on)


async def test_the_first_reminder_asks_the_backup_by_name(h: Harness, teams: Teams):
    run_id, _ = await asked(h)
    assert teams.announced[0].first == (), "a mark changes nothing on the first card"
    await backup(h, "dan")

    await run_until(h, ENDS)

    both = "Bob can decide it. So can Dan, the backup."
    assert [said[1] for said in teams.reminders] == [both, both]
    events = [e for e in await h.log.read_after(run_id, 0) if isinstance(e, ApprovalReminded)]
    assert [e.summary for e in events] == [
        "Reminded Bob. Asked Dan, the backup.",
        "Reminded Bob and Dan that the approval request still waits.",
    ], "the backup is asked once"
    assert [p.id for p in events[0].data.sent_to] == ["bob", "dan"]


async def test_a_backup_whose_own_work_it_is_is_not_asked(h: Harness, teams: Teams):
    await backup(h, "alice")
    await asked(h)

    await go_to(h, FIRST)

    assert teams.reminders == [
        [
            "Still waiting for an Approver.",
            "Bob or Dan can decide it.",
            "Alice is the backup, but this is their own work.",
        ]
    ]


async def test_a_backup_who_approved_first_is_left_out_of_the_second_step(h: Harness, teams: Teams):
    await backup(h, "bob")
    _, approval_id = await asked(h, two=True)
    await answer(h, approval_id, BOB, Verdict.APPROVE)

    await go_to(h, FIRST)

    assert teams.reminders == [["Still waiting for an Approver.", "Dan can decide it."]]


async def test_a_backup_who_lost_the_role_is_not_asked(h: Harness, teams: Teams):
    await backup(h, "dan")
    await asked(h)
    assert isinstance(await People(h.db).remove(BOB, "dan"), Person)

    await go_to(h, FIRST)

    assert teams.reminders == [["Still waiting for an Approver.", "Bob can decide it."]]


async def test_the_first_card_names_the_backup_when_only_a_backup_may_decide(
    h: Harness, teams: Teams
):
    await backup(h, "dan")
    await approver(h, "bob", False)
    _, approval_id = await asked(h)

    assert [said(one) for one in teams.announced[0].first] == [
        "Only Dan, the backup, can decide it."
    ]
    home = (await h.orchestrator.runs_for(DAN)).asks
    assert [ask.approval_id for ask in home] == [approval_id], "Needs you lists it all the same"
    await go_to(h, FIRST)
    assert teams.reminders[0][1] == "Only Dan, the backup, can decide it."


async def test_a_backup_may_decide_before_anyone_reminded_them(h: Harness, teams: Teams):
    await backup(h, "dan")
    run_id, approval_id = await asked(h)
    home = (await h.orchestrator.runs_for(DAN)).asks
    assert [ask.approval_id for ask in home] == [approval_id]
    await h.orchestrator.decide(
        approval_id, DAN, 0, Verdict.APPROVE, await digest_of(h, approval_id)
    )
    assert not isinstance(await h.state(run_id), AwaitingApproval)


async def test_remind_after_counts_from_the_next_request(h: Harness, teams: Teams):
    settings = NobodyAnswers(h.db)
    await settings.set_remind_after(ALICE, "1_day")
    _, approval_id = await asked(h, two=True)
    await settings.set_remind_after(ALICE, "2_hours")
    await answer(h, approval_id, BOB, Verdict.APPROVE)

    await go_to(h, at(4, 10))
    assert teams.reminders == [], "its second step keeps the working day it was sent with"
    await go_to(h, at(4, 10, 14))
    assert len(teams.reminders) == 1
