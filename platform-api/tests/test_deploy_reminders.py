"""A deploy's request that nobody answered reminds its Approvers (ADR 0076, steps 4 and 5). It is
sent on Tuesday 3 November 2026 at 10:00, Singapore time, so its reminders are due on Tuesday at
14:00 and on Wednesday at 15:00, and it ends on Thursday at 10:00."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import pytest

from platform_api.db import Database
from platform_api.orchestration.approvals import Approved, Closed, Ended, Open, Verdict
from platform_api.orchestration.deploy_approvals import DeployApprovals, SetUpRequest
from platform_api.orchestration.dispatch import CardNotice, MessageRef
from platform_api.orchestration.nobody_answers import NobodyAnswers
from platform_api.orchestration.people_store import People
from platform_api.shared import TEAM_TIME_ZONE, Principal, SeedPerson
from tests.conftest import PostgresUrls, truncate_all
from tests.support import ALICE, BOB, CAROL
from tests.test_deploy_approvals import ASK, DAN, DIGEST, PRESS, TWO, Channel, SetUps

pytestmark = pytest.mark.anyio

TICK = timedelta(seconds=5)
BOTH_MAY = "Bob or Dan can decide it."
WAITS = "Still waiting for an Approver."


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=TEAM_TIME_ZONE)


FIRST, LAST, ENDS = at(3, 14), at(4, 15), at(5, 10)


class Teams(Channel):
    """A channel in which a post can be held back, as a slow Teams holds one."""

    held: asyncio.Event | None = None
    posting: asyncio.Event

    async def announce(self, notice: CardNotice) -> MessageRef:
        ref = await super().announce(notice)
        if self.held is not None:
            self.posting.set()
            await self.held.wait()
        return ref

    @property
    def reminders(self) -> list[list[str]]:
        return [
            ["".join(piece.text for piece in one) for one in notice.reminder]
            for notice in self.posted
            if notice.reminder
        ]


@dataclass
class Lab:
    db: Database
    clock: dict[str, datetime]
    teams: Teams
    setups: SetUps
    approvals: DeployApprovals

    def copy(self) -> DeployApprovals:
        """The platform restarted, or a second copy of it, on the same database."""
        approvals = DeployApprovals(
            self.db, self.teams, People(self.db), "https://portal.example", TEAM_TIME_ZONE
        )
        approvals.serve(self.setups)
        return approvals

    async def go_to(self, when: datetime) -> None:
        for moment in (when, when + TICK):
            self.clock["now"] = moment
            await self.approvals.work_once()

    async def run_until(self, until: datetime) -> None:
        """The platform's check, every quarter of an hour until `until`."""
        while self.clock["now"] < until:
            await self.go_to(min(self.clock["now"] + timedelta(minutes=15), until))

    async def answer(self, request: SetUpRequest, who: Principal, verdict: Verdict) -> None:
        reason = "Not needed" if verdict is Verdict.DECLINE else None
        await self.approvals.decide(request.id, who, verdict, DIGEST, reason)

    async def rows(self) -> list[tuple[int, str, str | None, list[str] | None]]:
        """What the record keeps of each reminder."""
        async with self.db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT step_index, moment, came_of, named FROM orchestration.reminders"
                    " ORDER BY ends_at, step_index, due_at"
                )
            ).fetchall()
        return [(r["step_index"], r["moment"], r["came_of"], r["named"]) for r in rows]


@pytest.fixture
async def lab(postgres: PostgresUrls) -> AsyncIterator[Lab]:
    truncate_all(postgres.owner)
    clock = {"now": at(3, 10)}
    db = Database(postgres.contexts, clock=lambda: clock["now"])
    await db.open()
    try:
        seed = [
            SeedPerson(p.user_id, f"{p.user_id}@example.test", p.display, p.roles)
            for p in (ALICE, BOB, CAROL, DAN)
        ]
        assert await People(db).seed_dev(seed)
        teams, setups = Teams(), SetUps()
        approvals = DeployApprovals(db, teams, People(db), "https://portal.example", TEAM_TIME_ZONE)
        setups.approvals = approvals
        approvals.serve(setups)
        yield Lab(db, clock, teams, setups, approvals)
    finally:
        await db.close()


async def test_a_request_nobody_answers_reminds_twice_and_then_ends(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()

    await lab.run_until(ENDS + timedelta(days=1))

    assert lab.teams.reminders == [
        [WAITS, BOTH_MAY],
        [f"{WAITS} This ends tomorrow at 10:00.", BOTH_MAY],
    ], "never Alice, whose own work it is"
    asked, *again = lab.teams.posted
    assert [n.card for n in again] == [asked.card] * 2
    assert {n.open_url for n in again} == {asked.open_url}
    people = [BOB.user_id, DAN.user_id]
    assert await lab.rows() == [(0, "first", "sent", people), (0, "last", "sent", people)]
    state = await lab.approvals.get(request.id)
    assert state is not None and state.status == Closed(Ended.EXPIRED)
    assert (state.post, len(lab.teams.updated)) == ("sent", 1)


@pytest.mark.parametrize("queued", [False, True])
@pytest.mark.parametrize("how", ["approved", "declined", "withdrawn", "replaced", "ended"])
async def test_a_request_that_waits_no_more_reminds_nobody(lab: Lab, how: str, queued: bool):
    """Answered or ended before its reminder is due, or between its queue and its send."""
    request = await lab.approvals.send(ASK, PRESS)
    lab.clock["now"] = FIRST if queued else FIRST - TICK
    await lab.approvals.work_once()
    match how:
        case "approved":
            await lab.answer(request, BOB, Verdict.APPROVE)
        case "declined":
            await lab.answer(request, BOB, Verdict.DECLINE)
        case "withdrawn":
            await lab.approvals.withdraw_waiting(ASK.drafted_id)
        case "replaced":
            await lab.approvals.replace_waiting(ASK.drafted_id)
        case _:
            await lab.approvals.deploy_ended(request.id)

    await lab.run_until(ENDS)

    assert lab.teams.reminders == []
    assert {came_of for _, _, came_of, _ in await lab.rows()} <= {None, "dropped"}


async def test_the_second_step_is_reminded_from_when_it_began_without_who_approved_first(lab: Lab):
    request = await lab.approvals.send(TWO, PRESS)
    await lab.approvals.work_once()
    lab.clock["now"] = at(3, 13)
    await lab.answer(request, DAN, Verdict.APPROVE)

    await lab.run_until(at(3, 16, 45))
    assert lab.teams.reminders == []
    await lab.run_until(ENDS)

    assert lab.teams.reminders == [
        [WAITS, "Bob can decide it."],
        [f"{WAITS} This ends tomorrow at 10:00.", "Bob can decide it."],
    ]


@pytest.mark.parametrize("answered", [False, True])
async def test_a_request_asked_again_of_one_more_approver_starts_its_reminders_again(
    lab: Lab, answered: bool
):
    """The version came to need two Approvers, so the request has two working days again (ADR
    0070, section 4). What was queued for its earlier end goes no more."""
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    lab.clock["now"] = FIRST
    await lab.approvals.work_once()
    if answered:
        await lab.answer(request, DAN, Verdict.APPROVE)
    await lab.approvals.ask_more(request.id, 2)

    await lab.run_until(at(3, 17, 45))
    assert lab.teams.reminders == []
    await lab.run_until(at(5, 13, 45))

    who = "Bob can decide it." if answered else BOTH_MAY
    assert lab.teams.reminders == [[WAITS, who], [f"{WAITS} This ends today at 14:00.", who]]


async def test_two_copies_of_the_platform_send_it_once(lab: Lab):
    await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    copies = [lab.approvals, lab.copy()]
    for when in (FIRST, LAST):
        for tick in range(4):
            lab.clock["now"] = when + tick * TICK
            await asyncio.gather(*(copy.work_once() for copy in copies))

    assert len(lab.teams.reminders) == 2


async def test_a_platform_back_after_both_were_due_sends_only_the_last(lab: Lab):
    await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()

    await lab.go_to(at(4, 16))
    await lab.run_until(at(4, 18))

    assert lab.teams.reminders == [[f"{WAITS} This ends tomorrow at 10:00.", BOTH_MAY]]
    assert [came_of for _, _, came_of, _ in await lab.rows()] == ["dropped", "sent"]


async def test_one_that_is_late_waits_for_working_hours(lab: Lab):
    await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()

    lab.clock["now"] = at(3, 19)
    await lab.run_until(at(4, 8, 55))
    assert lab.teams.reminders == []
    await lab.go_to(at(4, 9))

    assert len(lab.teams.reminders) == 1


async def test_one_queued_as_the_day_ends_goes_the_next_morning(lab: Lab):
    await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    lab.clock["now"] = at(3, 17, 59) + timedelta(seconds=58)
    await lab.approvals.work_once()

    await lab.run_until(at(4, 8, 55))
    assert lab.teams.reminders == []
    await lab.go_to(at(4, 9))

    assert len(lab.teams.reminders) == 1


async def test_a_restart_in_the_middle_of_a_send_may_repeat_it_and_changes_nothing_else(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    await hold_a_reminder(lab)
    stopped = asyncio.create_task(lab.approvals.work_once())
    await asyncio.wait_for(lab.teams.posting.wait(), 10)
    stopped.cancel()
    await asyncio.gather(stopped, return_exceptions=True)
    lab.teams.held = None

    lab.approvals = lab.copy()
    await lab.run_until(at(3, 18))

    assert len(lab.teams.reminders) == 2, "Teams took it twice"
    assert [came_of for _, _, came_of, _ in await lab.rows()] == ["sent", None]
    state = await lab.approvals.get(request.id)
    assert state is not None and state.status == Open(0)


async def hold_a_reminder(lab: Lab) -> None:
    """The first reminder is queued, and Teams doesn't answer its post until it is let go."""
    lab.clock["now"] = FIRST
    await lab.approvals.work_once()
    lab.teams.held, lab.teams.posting = asyncio.Event(), asyncio.Event()
    lab.clock["now"] += TICK


async def test_an_answer_and_the_other_jobs_never_wait_while_teams_is_slow(lab: Lab):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    await hold_a_reminder(lab)
    stop = asyncio.Event()
    working = asyncio.create_task(lab.approvals.work_forever(stop, timedelta(milliseconds=20)))
    await asyncio.wait_for(lab.teams.posting.wait(), 10)

    await asyncio.wait_for(lab.answer(request, BOB, Verdict.APPROVE), 5)
    async with asyncio.timeout(5):
        while not lab.setups.asked:
            await asyncio.sleep(0.01)

    assert lab.teams.held is not None
    lab.teams.held.set()
    stop.set()
    lab.approvals.nudge()
    await asyncio.wait_for(working, 5)
    assert [came_of for _, _, came_of, _ in await lab.rows()] == ["sent", None]


async def test_it_names_whoever_is_an_approver_as_it_goes(lab: Lab):
    await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    await approver(lab, CAROL, True)
    await approver(lab, DAN, False)

    await lab.go_to(FIRST)

    assert lab.teams.reminders == [[WAITS, "Bob or Carol can decide it."]]


NOBODY_ELSE = "Nobody else can approve this. Ask an Admin to add an Approver."
THE_ADMINS = "The Admins are Alice and Bob."


async def test_the_admins_hear_when_nobody_may_decide_and_one_added_can_still_answer(lab: Lab):
    request = await lab.approvals.send(replace(ASK, parties=ASK.parties | {BOB.user_id}), PRESS)
    await lab.approvals.work_once()
    assert lab.teams.posted[0].first == ()
    await approver(lab, DAN, False)

    await lab.go_to(FIRST)

    assert lab.teams.reminders == [[WAITS, NOBODY_ELSE, THE_ADMINS]]
    assert (await lab.rows())[0] == (0, "first", "sent", [ALICE.user_id, BOB.user_id])
    await approver(lab, CAROL, True)
    await lab.go_to(LAST)
    assert lab.teams.reminders[1][1:] == ["Carol can decide it."]
    await lab.answer(request, CAROL, Verdict.APPROVE)
    state = await lab.approvals.get(request.id)
    assert state is not None and isinstance(state.status, Approved)


async def test_a_reminder_that_would_name_nobody_is_not_sent(lab: Lab):
    """No Admin is on the list and nobody may decide. An Approver added later still hears."""
    await lab.approvals.send(replace(ASK, parties=ASK.parties | {BOB.user_id}), PRESS)
    await lab.approvals.work_once()
    await approver(lab, DAN, False)
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute("UPDATE orchestration.people SET is_admin = false")

    await lab.go_to(FIRST)

    assert lab.teams.reminders == []
    assert (await lab.rows())[0][:3] == (0, "first", "dropped")
    await approver(lab, CAROL, True)
    await lab.go_to(LAST)
    assert [lines[1:] for lines in lab.teams.reminders] == [["Carol can decide it."]]


async def test_a_request_nobody_may_decide_as_it_is_posted_tells_the_admins(lab: Lab):
    """Someone lost the role between the press and the post."""
    await lab.approvals.send(replace(ASK, parties=ASK.parties | {BOB.user_id}), PRESS)
    await approver(lab, DAN, False)

    await lab.approvals.work_once()

    (asked,) = lab.teams.posted
    said = ["".join(piece.text for piece in one) for one in asked.first]
    assert (said, asked.reminder) == ([NOBODY_ELSE, THE_ADMINS], ())


async def test_a_backup_is_asked_by_the_reminder_and_the_setting_is_kept_with_the_request(
    lab: Lab,
):
    settings = NobodyAnswers(lab.db)
    await settings.set_remind_after(ALICE, "2_hours")
    await lab.approvals.send(ASK, PRESS)
    await settings.set_remind_after(ALICE, "1_day")
    await settings.set_backup(ALICE, DAN.user_id, True)
    await lab.approvals.work_once()
    assert lab.teams.posted[0].first == ()

    await lab.go_to(at(3, 12))

    assert lab.teams.reminders == [[WAITS, "Bob can decide it. So can Dan, the backup."]]
    (waiting,) = await lab.approvals.waiting_for(DAN)
    assert [r.said for r in waiting.reminded] == ["Reminded Bob. Asked Dan, the backup."], (
        "the deploy's page shows it"
    )


async def approver(lab: Lab, who: Principal, on: bool) -> None:
    async with lab.db.transaction("orchestration") as uow:
        await uow.conn.execute(
            "UPDATE orchestration.people SET is_approver = %s WHERE id = %s", (on, who.user_id)
        )


async def test_one_teams_never_takes_is_tried_until_the_next_is_due_and_logged(
    lab: Lab, caplog: pytest.LogCaptureFixture
):
    request = await lab.approvals.send(ASK, PRESS)
    await lab.approvals.work_once()
    lab.teams.fails = True
    await lab.run_until(LAST - timedelta(minutes=1))
    lab.teams.fails = False
    await lab.run_until(ENDS - timedelta(minutes=1))

    assert lab.teams.reminders == [[f"{WAITS} This ends tomorrow at 10:00.", BOTH_MAY]]
    assert [came_of for _, _, came_of, _ in await lab.rows()] == ["gave_up", "sent"]
    assert "The reminder to Bob and Dan could not be posted to Teams" in caplog.text
    state = await lab.approvals.get(request.id)
    assert state is not None and (state.status, state.post) == (Open(0), "sent")
