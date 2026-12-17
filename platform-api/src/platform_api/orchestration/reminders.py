"""The reminders of an approval request nobody answered (ADR 0076): when each one goes, whether it
is due, whether it still holds just before it goes, and what its card says.

Only this module decides that a reminder is due. The times come from when a step began to wait and
when its request ends. Each reminder has one row, which says once whether it was queued and what
came of it, so a second platform-api, a restart or a late check never asks for it twice. The run
outbox and the deploy jobs carry it from there. A reminder changes nothing about who may decide."""

from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal, NamedTuple
from zoneinfo import ZoneInfo

from platform_api.db import UnitOfWork, json
from platform_api.decision_card import DecisionLine, each, line
from platform_api.orchestration.approvals import (
    Decision,
    Gated,
    Open,
    approval_status,
    why_not,
)
from platform_api.orchestration.dispatch import RETRY_POLICY
from platform_api.orchestration.working_hours import (
    after_working_time,
    before_working_time,
    in_working_hours,
    next_working_moment,
)
from platform_api.shared import ApprovalId, Principal, Role, UserId, listed
from platform_api.wire import ApproverRef

type RemindAfter = Literal["2_hours", "4_hours", "1_day"]


class Waits(NamedTuple):
    after: timedelta
    """In working hours. A working day has nine."""
    words: str


WAITS: Final[Mapping[RemindAfter, Waits]] = {
    "2_hours": Waits(timedelta(hours=2), "2 working hours"),
    "4_hours": Waits(timedelta(hours=4), "4 working hours"),
    "1_day": Waits(timedelta(hours=9), "1 working day"),
}
"""How long a request waits with no answer before its first reminder. An Admin chooses one."""
USUAL: Final[RemindAfter] = "4_hours"
REMIND_AFTER_NOW: Final = (
    f"COALESCE((SELECT remind_after FROM orchestration.nobody_answers), '{USUAL}')"
)
"""The team's choice, which a request keeps as it is sent."""
BEFORE_THE_END: Final = timedelta(hours=4)
"""Working hours left when the last reminder goes."""
APART: Final = timedelta(hours=1)
"""The first reminder doesn't go when the last one is due within this."""
THEN_EVERY: Final = timedelta(minutes=5)
"""How often a reminder Teams didn't take is tried, after the first quick tries."""
A_TRY_TAKES: Final = timedelta(minutes=1)
"""A check every 5 seconds and one post to Teams fit in it, so a last try ends before the next
reminder is due."""

type Moment = Literal["first", "last"]
type CameOf = Literal["sent", "dropped", "gave_up"]
"""Teams took it, it no longer held when it was to go, or Teams never took it in time."""

STILL_WAITING: Final = "Still waiting for an Approver"
NOBODY_ELSE: Final = "Nobody else can approve this. Ask an Admin to add an Approver."
"""Said wherever nobody may decide: at Deploy to live, on a run's request and on a reminder."""


def reminder_times(
    began: datetime, ends: datetime, zone: ZoneInfo, remind_after: RemindAfter = USUAL
) -> Iterator[tuple[Moment, datetime]]:
    """The reminders of one step of a request, from when it began to wait and when the request
    ends. Each goes in working hours, so one due as a working day ends goes the next morning."""
    began = next_working_moment(began, zone)
    first = next_working_moment(after_working_time(began, WAITS[remind_after].after, zone), zone)
    last = before_working_time(ends, BEFORE_THE_END, zone)
    if first < ends:
        yield "first", first
    if began < last and (first < last or first >= ends):
        yield "last", last


@dataclass(frozen=True)
class Team:
    """Who holds the two roles a request asks, as the People list has them now."""

    approvers: Mapping[UserId, str]
    backups: frozenset[UserId]
    admins: tuple[ApproverRef, ...]


async def team_now(uow: UnitOfWork) -> Team:
    rows = await (
        await uow.conn.execute(
            "SELECT id, display, is_approver, is_backup, is_admin FROM orchestration.people"
            " WHERE removed_at IS NULL AND (is_approver OR is_admin) ORDER BY display, id"
        )
    ).fetchall()
    return Team(
        {UserId(row["id"]): str(row["display"]) for row in rows if row["is_approver"]},
        frozenset(UserId(row["id"]) for row in rows if row["is_backup"]),
        tuple(_ref(UserId(row["id"]), str(row["display"])) for row in rows if row["is_admin"]),
    )


async def remind_after_now(uow: UnitOfWork) -> RemindAfter:
    row = await (await uow.conn.execute(f"SELECT {REMIND_AFTER_NOW} AS remind_after")).fetchone()
    assert row is not None
    return row["remind_after"]


def _ref(user: UserId, name: str) -> ApproverRef:
    return ApproverRef(id=user, display=name)


@dataclass(frozen=True)
class Wait:
    """One step of a request that waits for an Approver now."""

    approval_id: ApprovalId
    step: int
    began: datetime
    ends: datetime
    may_decide: tuple[ApproverRef, ...]
    """Everyone the gate would let decide the step now, by name."""
    still_needs: int = 1
    """How many Approvers it needs yet, this step's included."""
    admins: tuple[ApproverRef, ...] = ()
    remind_after: RemindAfter = USUAL
    """The wait its request was sent with."""
    backups: frozenset[UserId] = frozenset()
    """The marks among those who may decide it."""
    own_work: tuple[ApproverRef, ...] = ()
    """The backups who can't decide it, because it is their own work."""

    @property
    def others(self) -> tuple[ApproverRef, ...]:
        """Who may decide it and is no backup."""
        return tuple(p for p in self.may_decide if p.id not in self.backups)

    @property
    def asked_last(self) -> tuple[ApproverRef, ...]:
        """The backups who may decide it."""
        return tuple(p for p in self.may_decide if p.id in self.backups)

    @property
    def told(self) -> tuple[ApproverRef, ...]:
        """The Admins, when fewer people may decide it than it still needs. Only they can add an
        Approver."""
        return self.admins if len(self.may_decide) < self.still_needs else ()


def wait_of(
    request: Gated,
    decisions: Sequence[Decision],
    asked_at: datetime,
    remind_after: RemindAfter,
    team: Team,
    now: datetime,
) -> Wait | None:
    """What the request waits for now, or None once it was answered or ended, or its time ran out.
    A second step began to wait at the first Approver's yes."""
    status = approval_status(request, decisions)
    if not isinstance(status, Open) or request.expires_at is None or request.expires_at <= now:
        return None
    began = max((asked_at, *(d.at for d in decisions)))
    named = sorted(team.approvers.items(), key=lambda one: (one[1], one[0]))
    people = tuple(
        _ref(user, name)
        for user, name in named
        if why_not(request, decisions, Principal(user, frozenset({Role.APPROVER}), name)) is None
    )
    still_needs = len(request.policy.steps) - status.next_step
    return Wait(
        request.id,
        status.next_step,
        began,
        request.expires_at,
        people,
        still_needs,
        team.admins,
        remind_after,
        team.backups & {person.id for person in people},
        tuple(_ref(u, n) for u, n in named if u in team.backups and u in request.parties),
    )


def first_lines(wait: Wait | None) -> tuple[DecisionLine, ...]:
    """What the card that asks says above its title, when too few may decide it or only a backup
    may. Empty for any other request, whose card says who may decide in a row of its own."""
    if wait is None:
        return ()
    only = () if wait.others else _who_can(wait)
    return *only, *_too_few(wait)


def _who_can(wait: Wait) -> tuple[DecisionLine, ...]:
    """Who may decide it, the backups after the others. Empty when nobody may."""
    others = [person.display for person in wait.others]
    backups = [person.display for person in wait.asked_last]
    mark = "the backup" if len(backups) == 1 else "the backups"
    if not backups:
        return (line(*each(others, "or"), " can decide it."),) if others else ()
    if not others:
        return (line("Only ", *each(backups, "or"), f", {mark}, can decide it."),)
    return (
        line(*each(others, "or"), " can decide it. So can ", *each(backups, "and"), f", {mark}."),
    )


def _not_asked(wait: Wait) -> tuple[DecisionLine, ...]:
    own = [person.display for person in wait.own_work]
    if not own:
        return ()
    are = "is the backup" if len(own) == 1 else "are backups"
    return (line(*each(own), f" {are}, but this is their own work."),)


def _too_few(wait: Wait) -> tuple[DecisionLine, ...]:
    if not wait.told:
        return ()
    could = [person.display for person in wait.may_decide]
    why = (
        line(
            "This needs two Approvers, and only ",
            *each(could),
            " can approve it. Ask an Admin to add an Approver.",
        )
        if could
        else line(NOBODY_ELSE)
    )
    return why, line("The Admins are ", *each([admin.display for admin in wait.told]), ".")


def reminder_lines(
    moment: Moment, wait: Wait, now: datetime, zone: ZoneInfo
) -> tuple[DecisionLine, ...]:
    """Why the card comes again and who it is for, above the request's own card."""
    why = f"{STILL_WAITING}."
    if moment == "last":
        why = f"{why} This ends {_day_and_time(wait.ends, now, zone)}."
    return line(why), *_who_can(wait), *_not_asked(wait), *_too_few(wait)


def names_of(people: Sequence[ApproverRef]) -> str:
    return listed([person.display for person in people])


def told_words(wait: Wait) -> str:
    """The log's sentence about the Admins. Empty when there was nothing to tell them."""
    if not wait.told:
        return ""
    why = "It needs one more Approver" if wait.may_decide else "Nobody else can approve it"
    return f"{why}, so the Admins were told: {names_of(wait.told)}."


def reminded_words(wait: Wait, newly: Collection[UserId]) -> str:
    """The log's sentence about who a reminder asked. Empty when nobody may decide. `newly` is the
    backups no earlier reminder of the request named."""
    asked = [p for p in wait.may_decide if p.id in newly]
    reminded = [p for p in wait.may_decide if p.id not in newly]
    if not asked:
        who = names_of(reminded)
        return f"Reminded {who} that the approval request still waits." if who else ""
    before = f"Reminded {names_of(reminded)}. " if reminded else ""
    return f"{before}Asked {names_of(asked)}, the backup{'s' if len(asked) > 1 else ''}."


def _day_and_time(at: datetime, now: datetime, zone: ZoneInfo) -> str:
    here, today = at.astimezone(zone), now.astimezone(zone).date()
    day = {0: "today", 1: "tomorrow"}.get((here.date() - today).days, f"on {here:%A}")
    return f"{day} at {here:%H:%M}"


def next_try(failures: int, now: datetime, until: datetime, zone: ZoneInfo) -> datetime | None:
    """When to try again after this many failed tries, in working hours, or None to give up, as
    the hour before the next reminder or the end comes first."""
    quick = RETRY_POLICY.delays
    delay = quick[failures - 1] if failures <= len(quick) else THEN_EVERY
    again = next_working_moment(now + delay, zone)
    return again if again + A_TRY_TAKES < until else None


@dataclass(frozen=True)
class Due:
    """A reminder to queue now, exactly once."""

    approval_id: ApprovalId
    step: int
    moment: Moment


@dataclass(frozen=True)
class Go:
    """It still holds, and may be posted until `until`: an hour before the next reminder, or the
    end."""

    lines: tuple[DecisionLine, ...]
    wait: Wait
    newly: frozenset[UserId]
    """The backups no earlier reminder of the request named."""
    until: datetime

    @property
    def people(self) -> tuple[ApproverRef, ...]:
        """Everyone it names: who may decide it, and the Admins when they are told."""
        return tuple({p.id: p for p in (*self.wait.may_decide, *self.wait.told)}.values())

    @property
    def said(self) -> str:
        """Who it asked and who it told, as the log keeps it."""
        words = reminded_words(self.wait, self.newly), told_words(self.wait)
        return " ".join(filter(None, words))


@dataclass(frozen=True)
class Reminded:
    """A reminder that went out, as the page of its request shows it."""

    at: datetime
    said: str


async def reminders_sent(uow: UnitOfWork, approval_id: ApprovalId) -> tuple[Reminded, ...]:
    """The reminders of a request that went out, in order."""
    rows = await (
        await uow.conn.execute(
            "SELECT came_of_at, said FROM orchestration.reminders"
            " WHERE approval_id = %s AND came_of = 'sent' AND said IS NOT NULL"
            " ORDER BY came_of_at, step_index",
            (approval_id,),
        )
    ).fetchall()
    return tuple(Reminded(row["came_of_at"], row["said"]) for row in rows)


@dataclass(frozen=True)
class Later:
    at: datetime


class Reminders:
    """Each reminder's row, kept by the request, the step, the end the request had, and which of
    the two it is. A request that is given two working days again has a new end, so its reminders
    start again and the earlier ones hold no more."""

    def __init__(self, zone: ZoneInfo) -> None:
        self._zone = zone

    async def due(self, uow: UnitOfWork, waits: Collection[Wait], now: datetime) -> list[Due]:
        """The reminders to queue now, at most one for a wait: a late check drops an earlier one
        when a later one is due too, or soon. The caller queues them in this transaction. Nothing is
        due outside working hours."""
        await self._keep_times(uow, waits)
        if not waits or not in_working_hours(now, self._zone):
            return []
        # No SKIP LOCKED: a second platform-api waits here, then finds the rows taken. Skipping
        # could let each of the two send one reminder of the same wait.
        rows = await (
            await uow.conn.execute(
                "SELECT approval_id, step_index, ends_at, moment, due_at"
                " FROM orchestration.reminders"
                " WHERE approval_id = ANY(%s) AND due_at <= %s AND queued_at IS NULL"
                " AND came_of IS NULL"
                " ORDER BY approval_id, step_index, ends_at, due_at FOR UPDATE",
                ([wait.approval_id for wait in waits], now + APART),
            )
        ).fetchall()
        held = {(wait.approval_id, wait.step, wait.ends) for wait in waits}
        newest: dict[tuple[str, int, datetime], tuple[Moment, bool]] = {}
        for row in rows:
            wait = (row["approval_id"], int(row["step_index"]), row["ends_at"])
            if wait not in held:
                continue
            newest[wait] = (row["moment"], row["due_at"] <= now)
        for (approval_id, step, ends), (moment, goes) in newest.items():
            await uow.conn.execute(
                "UPDATE orchestration.reminders SET"
                " queued_at = CASE WHEN moment = %(moment)s AND %(goes)s THEN %(now)s END,"
                " came_of = CASE WHEN moment <> %(moment)s THEN 'dropped' END,"
                " came_of_at = CASE WHEN moment <> %(moment)s THEN %(now)s END"
                " WHERE approval_id = %(approval_id)s AND step_index = %(step)s"
                " AND ends_at = %(ends)s AND due_at <= %(due_by)s"
                " AND queued_at IS NULL AND came_of IS NULL",
                {
                    "moment": moment,
                    "goes": goes,
                    "now": uow.now,
                    "approval_id": approval_id,
                    "step": step,
                    "ends": ends,
                    "due_by": now + APART,
                },
            )
        return [
            Due(ApprovalId(approval_id), step, moment)
            for (approval_id, step, _), (moment, goes) in newest.items()
            if goes
        ]

    async def _keep_times(self, uow: UnitOfWork, waits: Collection[Wait]) -> None:
        """Keeps the times of each wait not seen before. They never move after that. In one order,
        so two copies of the platform never wait for each other."""
        if not waits:
            return
        rows = await (
            await uow.conn.execute(
                "SELECT DISTINCT approval_id, step_index, ends_at FROM orchestration.reminders"
                " WHERE approval_id = ANY(%s)",
                ([wait.approval_id for wait in waits],),
            )
        ).fetchall()
        seen = {(row["approval_id"], int(row["step_index"]), row["ends_at"]) for row in rows}
        for wait in sorted(waits, key=lambda one: one.approval_id):
            if (wait.approval_id, wait.step, wait.ends) in seen:
                continue
            for moment, due_at in reminder_times(
                wait.began, wait.ends, self._zone, wait.remind_after
            ):
                await uow.conn.execute(
                    "INSERT INTO orchestration.reminders"
                    " (approval_id, step_index, ends_at, moment, due_at)"
                    " VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                    (wait.approval_id, wait.step, wait.ends, moment, due_at),
                )

    async def standing(
        self, uow: UnitOfWork, due: Due, wait: Wait | None, now: datetime
    ) -> Go | Later | None:
        """Whether a queued reminder still holds, read just before it goes. `wait` is what its
        request waits for now. One that holds no more is dropped here, for good: its request was
        answered, ended, went on to another step or was given more time, or the next reminder is
        due or soon will be. One that nobody may decide goes to the Admins, and with no Admin on the
        list either it would name nobody, so it is dropped too."""
        stands = None if wait is None or wait.step != due.step else await self._of(uow, due, wait)
        if wait is not None and stands is not None and now < stands:
            if not in_working_hours(now, self._zone):
                opens = next_working_moment(now, self._zone)
                if opens < stands:
                    return Later(opens)
            else:
                lines = reminder_lines(due.moment, wait, now, self._zone)
                newly = wait.backups - await self._named_before(uow, wait.approval_id)
                go = Go(lines, wait, newly, stands)
                if go.people:
                    return go
        await self.came_of(uow, due, "dropped")
        return None

    async def _named_before(self, uow: UnitOfWork, approval_id: ApprovalId) -> set[UserId]:
        rows = await (
            await uow.conn.execute(
                "SELECT named FROM orchestration.reminders"
                " WHERE approval_id = %s AND came_of = 'sent' AND named IS NOT NULL",
                (approval_id,),
            )
        ).fetchall()
        return {UserId(user) for row in rows for user in row["named"]}

    async def _of(self, uow: UnitOfWork, due: Due, wait: Wait) -> datetime | None:
        """Until when this reminder of the wait may go. None when it was queued for an earlier end
        of the request, or something came of it already."""
        rows = await (
            await uow.conn.execute(
                "SELECT moment, due_at, queued_at, came_of FROM orchestration.reminders"
                " WHERE approval_id = %s AND step_index = %s AND ends_at = %s",
                (wait.approval_id, wait.step, wait.ends),
            )
        ).fetchall()
        this = next((row for row in rows if row["moment"] == due.moment), None)
        if this is None or this["queued_at"] is None or this["came_of"] is not None:
            return None
        later = (r["due_at"] - APART for r in rows if r["due_at"] > this["due_at"])
        return min([wait.ends, *later])

    async def came_of(
        self,
        uow: UnitOfWork,
        due: Due,
        came_of: CameOf,
        named: Iterable[ApproverRef] = (),
        channel: str | None = None,
        said: str | None = None,
    ) -> None:
        """Keeps what came of a queued reminder: who it named, where it went and, once sent, the
        log's sentence about it. A request given
        more time has an earlier row too, which this leaves alone."""
        await uow.conn.execute(
            "UPDATE orchestration.reminders r SET came_of = %s, came_of_at = %s, named = %s,"
            " channel = %s, said = %s WHERE approval_id = %s AND step_index = %s AND moment = %s"
            " AND came_of IS NULL AND ends_at = (SELECT max(n.ends_at)"
            " FROM orchestration.reminders n WHERE n.approval_id = r.approval_id"
            " AND n.step_index = r.step_index AND n.moment = r.moment"
            " AND n.queued_at IS NOT NULL)",
            (
                came_of,
                uow.now,
                json([person.id for person in named]),
                channel,
                said,
                due.approval_id,
                due.step,
                due.moment,
            ),
        )
