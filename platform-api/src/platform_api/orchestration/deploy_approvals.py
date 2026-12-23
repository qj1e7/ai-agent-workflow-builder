"""Deploy approvals (ADR 0061, section 2): the yes that puts one version live, bound to that
version's digest, while approval is on.

The gate is the one every run's request goes through (approvals.py): any Approver on the team who
is not a party decides, a party is refused as own work, and a decision on another digest is
refused. One Approver decides, or two different ones, one after the other, for a version that
deletes or changes who has access (ADR 0070, section 3). Either may go first. The builder says how
many, from the version's risk. A request waits two working days in all, as ADR 0024 says, and a
new revision replaces one that still waits, also one the first of two has approved.

After the person's own step the platform posts the request in Teams, shows its outcome there,
and, once approved, tells the use case builder, whose deploy goes on from there. Each is a job
keyed by our own request id, retried on the run outbox's delays. A drafted workflow's deploy, a
change's and a fix's share this gate, keyed by the drafted id, the change id or the fix id."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol, cast
from zoneinfo import ZoneInfo

from platform_api.db import Database, UnitOfWork, json
from platform_api.decision_card import DecisionCard
from platform_api.orchestration import approvals
from platform_api.orchestration.approvals import (
    AnyApprover,
    ApprovalPolicy,
    ApprovalStatus,
    ApprovalStep,
    Approved,
    Closed,
    Decision,
    Declined,
    Ended,
    Open,
    Recorded,
    Refusal,
    Refused,
    Verdict,
    approval_status,
)
from platform_api.orchestration.dispatch import (
    RETRY_POLICY,
    UNCONFIRMED_POST,
    ApprovalChannel,
    CardNotice,
    DeliveryUnconfirmed,
    DispatchFailure,
    Identity,
    MessageRef,
    RetryPolicy,
    without_addresses,
)
from platform_api.orchestration.reminders import (
    USUAL,
    Due,
    Go,
    Later,
    Moment,
    RemindAfter,
    Reminded,
    Reminders,
    Wait,
    first_lines,
    names_of,
    next_try,
    remind_after_now,
    reminders_sent,
    team_now,
    told_words,
    wait_of,
)
from platform_api.orchestration.service import RolesNow, approvers_among
from platform_api.orchestration.working_hours import EXPIRES_AFTER, after_working_time
from platform_api.shared import ApprovalId, Digest, Principal, Role, UserId

log = logging.getLogger(__name__)

DEPLOY_LINK: Final = "/deploy-approvals/{approval_id}"
DECLINE_REASONS: Final = ("Too risky as it is", "Wrong project or channel", "Not needed")
"""Why an Approver declines a deploy, picked from a short list (chat-first README, 3 Dec)."""
type DeployDeclineReason = Literal["Too risky as it is", "Wrong project or channel", "Not needed"]
REASONS_NOW: Final[Mapping[str, str]] = {
    "Too risky without a yes": "Too risky as it is",
    "Too risky without approval": "Too risky as it is",
}
"""A reason recorded before 3 Dec 2026, in the words it reads in now."""
NOTHING_WENT_LIVE: Final = "Nothing went live."
SAY_IT: Final = ("never went live", "nothing went live")
"""Words that already say nothing went live."""


def ended_words(words: str | None) -> str:
    """What an ended deploy says: its own words, then that nothing went live unless they already
    say it."""
    if words is None:
        return NOTHING_WENT_LIVE
    return (
        words if any(said in words.lower() for said in SAY_IT) else f"{words} {NOTHING_WENT_LIVE}"
    )


LEASE: Final = timedelta(minutes=5)
"""Long enough for the builder to take a decided request in."""
WORK_EVERY: Final = timedelta(seconds=5)
type SetUpEnded = Literal["expired", "replaced", "withdrawn", "ended"]
"""How a deploy approval nobody decided ended: nobody answered in time, a new revision replaced
it, its drafted workflow was discarded, or its deploy ended without going live."""
STORED_AS: Final[Mapping[Ended, SetUpEnded]] = {
    Ended.EXPIRED: "expired",
    Ended.CANCELLED: "replaced",
    Ended.WITHDRAWN: "withdrawn",
    Ended.DEPLOY_ENDED: "ended",
}
ENDED_AS: Final[Mapping[str, Ended]] = {stored: ended for ended, stored in STORED_AS.items()}

type JobKind = Literal["announce", "outcome", "set_up", "remind"]
STEPS: Final[Mapping[int, tuple[ApprovalStep, ...]]] = {
    1: (ApprovalStep("Any Approver", AnyApprover()),),
    2: (
        ApprovalStep("First Approver", AnyApprover()),
        ApprovalStep("Second Approver", AnyApprover()),
    ),
}
"""The steps of a request, by how many Approvers it asks."""


def deploy_link(approval_id: ApprovalId) -> str:
    return DEPLOY_LINK.format(approval_id=approval_id)


def request_of(press: str) -> ApprovalId:
    """The id of the one request a press of Deploy to live makes, worked out from the press's own
    deploy id, so whoever sends it, and however often, names the same request."""
    return ApprovalId(f"apr_{press.removeprefix('dep_')}")


def press_of(approval_id: ApprovalId) -> str:
    """The deploy id of the press whose request this is, as `request_of` names it. A request from
    before 11 Dec 2026 has an id of its own, so this names no deploy there is."""
    return f"dep_{approval_id.removeprefix('apr_')}"


def set_up_ended(ended: Ended) -> SetUpEnded:
    """How a deploy approval nobody decided ended, in the word its page and its Teams card use."""
    return STORED_AS[ended]


@dataclass(frozen=True)
class DeployAsk:
    """What the builder sends for approval: one version, by its digest, with the parties it
    worked out and the words the Teams card shows."""

    drafted_id: str
    revision: int
    digest: Digest
    name: str
    in_short: str
    parties: frozenset[UserId]
    sent_by: UserId
    approvers: int = 1
    """How many different Approvers must say yes, one after the other."""


@dataclass(frozen=True)
class SetUpRequest:
    id: ApprovalId
    drafted_id: str
    revision: int
    digest: Digest
    name: str
    in_short: str
    policy: ApprovalPolicy
    parties: frozenset[UserId]
    sent_by: UserId
    created_at: datetime
    expires_at: datetime | None
    ended: Ended | None
    asked_again_at: datetime | None = None
    """When it last came to ask one more Approver, with two working days again."""
    remind_after: RemindAfter = USUAL
    """The team's choice as it was sent, which a later change leaves alone."""

    @property
    def approvers(self) -> int:
        """How many Approvers it asks."""
        return len(self.policy.steps)


@dataclass(frozen=True)
class SetUpState:
    """A request and its decisions, as the builder's views read them."""

    request: SetUpRequest
    status: ApprovalStatus
    decisions: tuple[Decision, ...]
    names: Mapping[UserId, str]
    """The name of the sender and of each person who decided."""
    post: Literal["waiting", "sent", "failed", "unconfirmed"]
    set_up: Literal["waiting", "done", "failed"] | None
    """None until it is approved."""
    reminded: tuple[Reminded, ...] = ()


@dataclass(frozen=True)
class ApprovedSetUp:
    approval_id: ApprovalId
    drafted_id: str
    revision: int
    digest: Digest
    approvers: tuple[UserId, ...]
    parties: frozenset[UserId]


@dataclass(frozen=True)
class SetUpFinished:
    """Set up, or refused for good with the reason the builder recorded. Never tried again."""


@dataclass(frozen=True)
class TryAgain:
    """n8n did not answer. The job tries again on the outbox's delays."""

    detail: str


class SetUps(Protocol):
    """What the use case builder does once a set-up is approved, which orchestration may not
    import. Each call is for one approval, so asking twice changes nothing."""

    async def set_up(self, approved: ApprovedSetUp) -> SetUpFinished | TryAgain: ...

    async def gave_up(self, approved: ApprovedSetUp, detail: str) -> None: ...

    async def card(self, approval_id: ApprovalId) -> DecisionCard | None:
        """The request's decision card as it stands now, for Teams to keep (ADR 0075). None when
        what it asks about is gone."""
        ...


@dataclass(frozen=True)
class Decided:
    status: ApprovalStatus
    decision: Decision
    repeated: bool


@dataclass(frozen=True)
class DecisionRefused:
    reason: Refusal


@dataclass(frozen=True)
class NoSuchRequest:
    pass


type SetUpDecision = Decided | DecisionRefused | NoSuchRequest


class DeployApprovals:
    def __init__(
        self,
        db: Database,
        channel: ApprovalChannel,
        people: RolesNow,
        public_base_url: str,
        time_zone: ZoneInfo,
        retry: RetryPolicy = RETRY_POLICY,
    ) -> None:
        self._db = db
        self._channel = channel
        self._people = people
        self._public_base_url = public_base_url.rstrip("/")
        self._zone = time_zone
        self._retry = retry
        self._setups: SetUps | None = None
        self._reminders = Reminders(time_zone)
        self._wake = asyncio.Event()
        self._aside: set[asyncio.Task[None]] = set()
        """The reminders being sent, each in a task of its own, so a slow Teams holds up no other
        job."""

    def serve(self, setups: SetUps) -> None:
        """The builder's side, bound once both are built."""
        self._setups = setups

    def nudge(self) -> None:
        self._wake.set()

    async def send(self, ask: DeployAsk, press: str) -> SetUpRequest:
        """The one request of this press, by its deploy id. Sending it again answers the request
        as it was sent, whether it waits, is decided or has ended. A request another press left
        waiting for the same subject is replaced, so a request never answers a press whose
        presser it doesn't name. The caller sends one press at a time."""
        approval_id = request_of(press)
        async with self._db.transaction("orchestration") as uow:
            requests = await _requests_of(uow, ask.drafted_id, lock=True)
            for sent in requests:
                if sent.id == approval_id:
                    return sent
            for waiting in requests:
                if await _waits(uow, waiting):
                    await self._end(uow, waiting, Ended.CANCELLED)
            remind_after = await remind_after_now(uow)
            request = SetUpRequest(
                id=approval_id,
                drafted_id=ask.drafted_id,
                revision=ask.revision,
                digest=ask.digest,
                name=ask.name,
                in_short=ask.in_short,
                policy=ApprovalPolicy(STEPS[ask.approvers]),
                parties=ask.parties,
                sent_by=ask.sent_by,
                created_at=uow.now,
                expires_at=after_working_time(uow.now, EXPIRES_AFTER, self._zone),
                ended=None,
                remind_after=remind_after,
            )
            await uow.conn.execute(
                "INSERT INTO orchestration.setup_requests (approval_id, drafted_id, revision,"
                " digest, name, in_short, policy, parties, sent_by, created_at, expires_at,"
                " remind_after) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    request.id,
                    request.drafted_id,
                    request.revision,
                    request.digest,
                    request.name,
                    request.in_short,
                    _policy_json(request.policy),
                    json(sorted(request.parties)),
                    request.sent_by,
                    request.created_at,
                    request.expires_at,
                    request.remind_after,
                ),
            )
            await _queue(uow, request.id, "announce", uow.now)
        self.nudge()
        return request

    async def replace_waiting(self, drafted_id: str) -> None:
        """A new revision replaces any request for the drafted workflow that still waits."""
        await self._end_waiting(drafted_id, Ended.CANCELLED)

    @contextlib.asynccontextmanager
    async def replacing_request(
        self, approval_id: ApprovalId, drafted_id: str, revision: int
    ) -> AsyncGenerator[bool]:
        """Hold the same request lock as a decision until the new revision commits. An edit
        that fails leaves the request open. Never cancel a later request for the same draft."""
        async with self._db.transaction("orchestration") as uow:
            request = await _request(uow, approval_id, lock=True)
            if (
                request is None
                or request.drafted_id != drafted_id
                or request.revision != revision
                or not await _waits(uow, request)
            ):
                yield False
                return
            # Stage cancellation and its notification before the builder can insert a
            # revision. Keep both invisible until that revision commits. An exception
            # in the builder then rolls back this still-open transaction as well.
            await self._end(uow, request, Ended.CANCELLED)
            yield True
        self.nudge()

    async def withdraw_waiting(self, drafted_id: str) -> None:
        """Its drafted workflow was discarded, so any request for it that still waits ends
        withdrawn, and no Approver can decide it. One already decided is left as it is."""
        await self._end_waiting(drafted_id, Ended.WITHDRAWN)

    async def _end_waiting(self, drafted_id: str, ended: Ended) -> None:
        async with self._db.transaction("orchestration") as uow:
            for request in await _requests_of(uow, drafted_id, lock=True):
                if await _waits(uow, request):
                    await self._end(uow, request, ended)
        self.nudge()

    async def ask_more(self, approval_id: ApprovalId, approvers: int) -> None:
        """The version needs more Approvers than it was sent to, as worked out again right
        before it moves (ADR 0070, section 4). The request keeps the yes it has and asks for the
        rest, with two working days again and a new Teams card. It never asks for fewer, and a
        request that was declined or ended stays as it is."""
        async with self._db.transaction("orchestration") as uow:
            request = await _request(uow, approval_id, lock=True)
            if request is None or request.approvers >= approvers:
                return
            status = approval_status(request, await _decisions(uow, approval_id))
            if not isinstance(status, Open | Approved):
                return
            await uow.conn.execute(
                "UPDATE orchestration.setup_requests SET policy = %s, expires_at = %s,"
                " asked_again_at = %s WHERE approval_id = %s",
                (
                    _policy_json(ApprovalPolicy(STEPS[approvers])),
                    after_working_time(uow.now, EXPIRES_AFTER, self._zone),
                    uow.now,
                    approval_id,
                ),
            )
            # What the first yes queued is put aside, done or not. The last yes queues it again.
            await uow.conn.execute(
                "UPDATE orchestration.setup_jobs SET done_at = %s, attempt = 0, error = NULL"
                " WHERE approval_id = %s AND kind <> 'announce'",
                (uow.now, approval_id),
            )
            await _queue(uow, approval_id, "announce", uow.now)
        log.info("%s now asks %d Approvers", approval_id, approvers)
        self.nudge()

    async def could_approve(self, parties: Iterable[UserId]) -> tuple[str, ...]:
        """The name of each Approver on the People list now who is not one of these parties."""
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT display FROM orchestration.people"
                    " WHERE is_approver AND NOT (id = ANY(%s)) ORDER BY display, id",
                    (list(parties),),
                )
            ).fetchall()
        return tuple(str(row["display"]) for row in rows)

    async def latest(self, drafted_id: str) -> SetUpState | None:
        """The newest request for the drafted workflow, read once, so its words never disagree."""
        async with self._db.transaction("orchestration") as uow:
            requests = await _requests_of(uow, drafted_id)
            return None if not requests else await self._state(uow, requests[-1])

    async def get(self, approval_id: ApprovalId) -> SetUpState | None:
        async with self._db.transaction("orchestration") as uow:
            request = await _request(uow, approval_id)
            return None if request is None else await self._state(uow, request)

    async def roles_now(self, person: UserId) -> frozenset[Role] | None:
        """The person's roles on the People list now, or None once they are off it."""
        async with self._db.transaction("orchestration") as uow:
            return await self._people.roles_now(uow, person)

    async def approvers_among(self, ids: Iterable[UserId]) -> frozenset[UserId]:
        """Who of them is an Approver on the People list now."""
        async with self._db.transaction("orchestration") as uow:
            return await approvers_among(self._people, uow, ids)

    async def names(self, ids: Iterable[UserId]) -> dict[UserId, str]:
        """Each person's name on the People list, or "Someone" for one no longer on it."""
        async with self._db.transaction("orchestration") as uow:
            return await _names(uow, ids)

    async def waiting(self) -> int:
        """How many deploy approvals still wait for a decision, whoever may decide them."""
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    f"SELECT {COLUMNS} FROM orchestration.setup_requests WHERE ended IS NULL"
                )
            ).fetchall()
            states = [await self._state(uow, _row_request(row)) for row in rows]
        return sum(not isinstance(s.status, Approved | Declined | Closed) for s in states)

    async def waiting_for(self, principal: Principal) -> list[SetUpState]:
        """Every deploy approval still waiting that this person may decide now, by the gate's own
        rule, the newest first."""
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    f"SELECT {COLUMNS} FROM orchestration.setup_requests WHERE ended IS NULL"
                    " ORDER BY created_at DESC, approval_id"
                )
            ).fetchall()
            states = [await self._state(uow, _row_request(row)) for row in rows]
            roles = await self._people.roles_now(uow, principal.user_id)
        now = replace(principal, roles=roles or frozenset())
        return [
            state
            for state in states
            if not isinstance(state.status, Approved | Declined | Closed)
            and approvals.why_not(state.request, state.decisions, now) is None
        ]

    async def why_not(self, state: SetUpState, principal: Principal) -> Refusal | None:
        """Why this person can't decide it now, by the gate's own rule, with their roles now."""
        async with self._db.transaction("orchestration") as uow:
            roles = await self._people.roles_now(uow, principal.user_id)
        now = replace(principal, roles=roles or frozenset())
        return approvals.why_not(state.request, state.decisions, now)

    async def decide(
        self,
        approval_id: ApprovalId,
        principal: Principal,
        verdict: Verdict,
        seen_digest: Digest,
        reason: DeployDeclineReason | None,
    ) -> SetUpDecision:
        """The gate's rules decide alone. A decline needs a reason from the short list, which the
        route holds to; it rides along only on a decline the gate recorded."""
        async with self._db.transaction("orchestration") as uow:
            request = await _request(uow, approval_id, lock=True)
            if request is None:
                return NoSuchRequest()
            decisions = await _decisions(uow, approval_id)
            roles = await self._people.roles_now(uow, principal.user_id)
            principal = replace(principal, roles=roles or frozenset())
            step = next(
                (
                    d.step_index
                    for d in decisions
                    if d.by == principal.user_id and d.verdict is verdict
                ),
                _next_step(request, decisions),
            )
            outcome = approvals.decide(
                request, decisions, principal, step, verdict, seen_digest, uow.now
            )
            if isinstance(outcome, Refused):
                return DecisionRefused(outcome.reason)
            if not isinstance(outcome, Recorded):
                return Decided(approval_status(request, decisions), outcome.decision, True)
            decision = outcome.decision
            if verdict is Verdict.DECLINE:
                decision = replace(decision, reason=reason)
            await _insert_decision(uow, decision)
            status = approval_status(request, (*decisions, decision))
            if isinstance(status, Approved | Declined):
                await _queue(uow, request.id, "outcome", uow.now)
            if isinstance(status, Approved):
                await _queue(uow, request.id, "set_up", uow.now)
        log.info(
            "%s %sd the set-up of %s revision %d",
            principal.user_id,
            verdict.value,
            request.drafted_id,
            request.revision,
        )
        self.nudge()
        return Decided(status, decision, False)

    async def deploy_ended(self, approval_id: ApprovalId) -> None:
        """Its deploy ended without going live, so the request ends with it (ADR 0061, amended 13
        Dec 2026). One nobody decided ends, leaves Needs you, takes no decision after, and its
        Teams card says it was cancelled and why. One approved keeps its approval, and its card is
        edited again to say why nothing went live beside who approved it. One declined or ended
        already stays as it is. Asking again changes nothing but the card's edit."""
        async with self._db.transaction("orchestration") as uow:
            request = await _request(uow, approval_id, lock=True)
            if request is None:
                return
            match approval_status(request, await _decisions(uow, approval_id)):
                case Open():
                    await self._end(uow, request, Ended.DEPLOY_ENDED)
                case Approved():
                    await _queue(uow, approval_id, "outcome", uow.now)
                case _:
                    return
        self.nudge()

    async def set_up_again(self, approval_id: ApprovalId) -> bool:
        """Tries the set-up of an approved request again, once its job gave up. False when there
        is nothing to try again."""
        async with self._db.transaction("orchestration") as uow:
            done = await uow.conn.execute(
                "UPDATE orchestration.setup_jobs SET gave_up_at = NULL, attempt = 0,"
                " next_at = %s, error = NULL"
                " WHERE approval_id = %s AND kind = 'set_up' AND gave_up_at IS NOT NULL",
                (uow.now, approval_id),
            )
            again = done.rowcount == 1
        self.nudge()
        return again

    async def work_forever(self, stop: asyncio.Event, every: timedelta = WORK_EVERY) -> None:
        while not stop.is_set():
            try:
                await self._work()
            except Exception:
                log.exception("the deploy approvals' jobs failed")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), every.total_seconds())
        await self._aside_sent()

    async def work_once(self, now: datetime | None = None) -> None:
        """One round, which ends once the reminders it sent aside are done."""
        await self._work(now)
        await self._aside_sent()

    async def _aside_sent(self) -> None:
        while going := [task for task in self._aside if not task.done()]:
            await asyncio.gather(*going, return_exceptions=True)

    async def _work(self, now: datetime | None = None) -> None:
        """Ends the requests nobody answered in time, does every job that is due, then queues the
        reminders that are."""
        now = now or self._db.clock()
        await self._expire(now)
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT approval_id, kind, step_index, moment, attempt"
                    " FROM orchestration.setup_jobs"
                    " WHERE done_at IS NULL AND gave_up_at IS NULL AND next_at <= %s"
                    " ORDER BY next_at FOR UPDATE SKIP LOCKED",
                    (now,),
                )
            ).fetchall()
            for row in rows:
                await uow.conn.execute(
                    "UPDATE orchestration.setup_jobs SET next_at = %s, attempt = attempt + 1"
                    " WHERE approval_id = %s AND kind = %s AND step_index = %s AND moment = %s",
                    (
                        now + LEASE,
                        row["approval_id"],
                        row["kind"],
                        row["step_index"],
                        row["moment"],
                    ),
                )
        for row in rows:
            approval_id, kind = ApprovalId(row["approval_id"]), row["kind"]
            if kind == "remind":
                due = Due(approval_id, int(row["step_index"]), row["moment"])
                task = asyncio.create_task(self._remind(due, int(row["attempt"]) + 1, now))
                self._aside.add(task)
                task.add_done_callback(self._aside.discard)
                continue
            try:
                failed = await self._job(approval_id, kind)
            except DeliveryUnconfirmed:
                failed = UNCONFIRMED_POST
            except DispatchFailure as error:
                failed = str(error)
            except Exception as error:
                log.exception("set-up job %s of %s failed", kind, approval_id)
                failed = f"the job could not be done ({type(error).__name__})"
            await self._after(approval_id, kind, int(row["attempt"]) + 1, failed, now)
        await self._queue_reminders(now)

    async def _waits(
        self, uow: UnitOfWork, now: datetime, only: ApprovalId | None = None
    ) -> list[Wait]:
        """What each waiting request waits for now, or only this one's."""
        rows = await (
            await uow.conn.execute(
                f"SELECT {COLUMNS} FROM orchestration.setup_requests"
                " WHERE ended IS NULL AND expires_at > %s"
                " AND approval_id = COALESCE(%s, approval_id)",
                (now, only),
            )
        ).fetchall()
        if not rows:
            return []
        team = await team_now(uow)
        waits: list[Wait] = []
        for request in map(_row_request, rows):
            decided = await _decisions(uow, request.id)
            asked_at = request.asked_again_at or request.created_at
            wait = wait_of(request, decided, asked_at, request.remind_after, team, now)
            if wait is not None:
                waits.append(wait)
        return waits

    async def _queue_reminders(self, now: datetime) -> None:
        """Queues each reminder that is due, once (ADR 0076). The next round sends it."""
        async with self._db.transaction("orchestration") as uow:
            for due in await self._reminders.due(uow, await self._waits(uow, now), now):
                await _queue(uow, due.approval_id, "remind", uow.now, due.step, due.moment)

    async def _remind(self, due: Due, tried: int, now: datetime) -> None:
        """Posts a reminder that still holds. Its request is read again once the card is ready,
        and no lock is held while Teams answers, so an answer never waits for it. One Teams
        doesn't take is tried until an hour before the next, or until the request ends, and
        changes nothing about the request."""
        now = max(now, self._db.clock())
        try:
            notice = await self._card(due.approval_id)
            async with self._db.transaction("orchestration") as uow:
                go = await self._still(uow, due, tried, now)
            if go is None:
                return
            ref = await self._channel.announce(replace(notice, reminder=go.lines))
            async with self._db.transaction("orchestration") as uow:
                await self._reminders.came_of(uow, due, "sent", go.people, ref.channel, go.said)
                await _settle(uow, due, tried, done_at=uow.now)
            log.info("%s: %s", due.approval_id, go.said)
        except Exception as error:
            said = str(error) if isinstance(error, DispatchFailure) else type(error).__name__
            await self._remind_failed(
                due, tried, without_addresses(said), now, isinstance(error, DeliveryUnconfirmed)
            )

    async def _still(self, uow: UnitOfWork, due: Due, tried: int, now: datetime) -> Go | None:
        """The reminder, if it is to go now. One that holds no more is done, and one that comes
        outside working hours waits for them."""
        wait = next(iter(await self._waits(uow, now, due.approval_id)), None)
        match await self._reminders.standing(uow, due, wait, now):
            case Go() as go:
                return go
            case Later(opens):
                await _settle(uow, due, tried, next_at=opens)
            case None:
                await _settle(uow, due, tried, done_at=uow.now)
        return None

    async def _remind_failed(
        self, due: Due, tried: int, said: str, now: datetime, unconfirmed: bool
    ) -> None:
        async with self._db.transaction("orchestration") as uow:
            go = await self._still(uow, due, tried, now)
            if go is None:
                return
            again_at = next_try(tried, now, go.until, self._zone)
            if again_at is not None and not unconfirmed:
                await _settle(uow, due, tried, next_at=again_at, error=said)
                return
            await self._reminders.came_of(uow, due, "gave_up", go.people)
            await _settle(uow, due, tried, gave_up_at=uow.now, error=said)
        log.warning(
            "%s: The reminder to %s could not be posted to Teams: %s",
            due.approval_id,
            names_of(go.people),
            said,
        )

    async def _job(self, approval_id: ApprovalId, kind: JobKind) -> str | None:
        """None when done, else why it failed, for a try again."""
        async with self._db.transaction("orchestration") as uow:
            request = await _request(uow, approval_id)
            assert request is not None
            state = await self._state(uow, request)
        match kind:
            case "announce":
                notice = await self._card(request.id)
                async with self._db.transaction("orchestration") as uow:
                    wait = next(iter(await self._waits(uow, uow.now, request.id)), None)
                ref = await self._channel.announce(replace(notice, first=first_lines(wait)))
                if wait is not None and wait.told:
                    log.info("%s: %s", approval_id, told_words(wait))
                async with self._db.transaction("orchestration") as uow:
                    await uow.conn.execute(
                        "UPDATE orchestration.setup_requests SET message = %s"
                        " WHERE approval_id = %s",
                        (
                            json({"channel": ref.channel, "id": ref.id, "identity": ref.identity}),
                            request.id,
                        ),
                    )
                return None
            case "outcome":
                ref = await self._message(request.id)
                if ref is None:
                    return "it was never posted in Teams"
                if ref.identity != await self._channel.identity_now():
                    # The outcome goes only to the channel that had the request, as a run
                    # approval's does (ADR 0063, section 6). It is posted to no other.
                    log.warning(
                        "the outcome of %s was not posted: the Teams channel that had the request"
                        " isn't the one in use",
                        request.id,
                    )
                    return None
                await self._channel.update(ref, await self._card(request.id))
                return None
            case "set_up":
                setups = self._setups
                assert setups is not None
                match await setups.set_up(_approved(state)):
                    case SetUpFinished():
                        return None
                    case TryAgain(detail):
                        return detail
            case "remind":
                raise AssertionError("a reminder is sent in a task of its own")

    async def _after(
        self, approval_id: ApprovalId, kind: JobKind, tried: int, failed: str | None, now: datetime
    ) -> None:
        """Keeps what came of a try only while the job still holds the lease the try took. An
        ask to show the outcome again, made during the try, takes the lease back, so the job runs
        again with what is true then (the Fable review of walk 4's fixes, minor 4)."""
        async with self._db.transaction("orchestration") as uow:
            if failed is None:
                await uow.conn.execute(
                    "UPDATE orchestration.setup_jobs SET done_at = %s, error = NULL"
                    " WHERE approval_id = %s AND kind = %s AND attempt = %s",
                    (uow.now, approval_id, kind, tried),
                )
                return
            said = without_addresses(failed)
            log.warning("set-up job %s of %s failed on try %d: %s", kind, approval_id, tried, said)
            if tried <= len(self._retry.delays) and failed != UNCONFIRMED_POST:
                await uow.conn.execute(
                    "UPDATE orchestration.setup_jobs SET next_at = %s, error = %s"
                    " WHERE approval_id = %s AND kind = %s AND attempt = %s",
                    (now + self._retry.delays[tried - 1], said, approval_id, kind, tried),
                )
                return
            gave_up = await uow.conn.execute(
                "UPDATE orchestration.setup_jobs SET gave_up_at = %s, error = %s"
                " WHERE approval_id = %s AND kind = %s AND attempt = %s",
                (uow.now, said, approval_id, kind, tried),
            )
            if gave_up.rowcount == 0:
                return
            request = await _request(uow, approval_id)
            assert request is not None
            state = await self._state(uow, request)
        if kind == "set_up" and self._setups is not None:
            await self._setups.gave_up(_approved(state), said)

    async def _expire(self, now: datetime) -> None:
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT approval_id FROM orchestration.setup_requests r"
                    " WHERE r.ended IS NULL AND r.expires_at <= %s"
                    " AND (SELECT count(*) FROM orchestration.setup_decisions d"
                    "  WHERE d.approval_id = r.approval_id) < jsonb_array_length(r.policy)"
                    " AND NOT EXISTS (SELECT 1 FROM orchestration.setup_decisions d"
                    "  WHERE d.approval_id = r.approval_id AND d.verdict = %s)",
                    (now, Verdict.DECLINE.value),
                )
            ).fetchall()
        for row in rows:
            async with self._db.transaction("orchestration") as uow:
                request = await _request(uow, ApprovalId(row["approval_id"]), lock=True)
                if request is not None and await _waits(uow, request):
                    await self._end(uow, request, Ended.EXPIRED)

    async def _end(self, uow: UnitOfWork, request: SetUpRequest, ended: Ended) -> None:
        await uow.conn.execute(
            "UPDATE orchestration.setup_requests SET ended = %s, ended_at = %s"
            " WHERE approval_id = %s AND ended IS NULL",
            (STORED_AS[ended], uow.now, request.id),
        )
        await _queue(uow, request.id, "outcome", uow.now)

    async def _state(self, uow: UnitOfWork, request: SetUpRequest) -> SetUpState:
        decisions = tuple(await _decisions(uow, request.id))
        names = await _names(uow, {request.sent_by, *(d.by for d in decisions)})
        jobs = {
            row["kind"]: row
            for row in await (
                await uow.conn.execute(
                    "SELECT kind, done_at, gave_up_at, error FROM orchestration.setup_jobs"
                    " WHERE approval_id = %s",
                    (request.id,),
                )
            ).fetchall()
        }
        status = approval_status(request, decisions)
        announcement = jobs.get("announce")
        posted = _job_state(announcement)
        uncertain = (
            posted == "failed"
            and announcement is not None
            and announcement["error"] == UNCONFIRMED_POST
        )
        set_up = _job_state(jobs.get("set_up"))
        return SetUpState(
            request,
            status,
            decisions,
            names,
            "unconfirmed" if uncertain else "sent" if posted == "done" else posted,
            set_up if isinstance(status, Approved) else None,
            await reminders_sent(uow, request.id),
        )

    async def _message(self, approval_id: ApprovalId) -> MessageRef | None:
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT message FROM orchestration.setup_requests WHERE approval_id = %s",
                    (approval_id,),
                )
            ).fetchone()
        held: object = None if row is None else row["message"]
        if not isinstance(held, dict):
            return None
        kept = cast(dict[str, str], held)
        return MessageRef(
            channel=kept["channel"], id=kept["id"], identity=Identity(kept["identity"])
        )

    async def _card(self, approval_id: ApprovalId) -> CardNotice:
        card = None if self._setups is None else await self._setups.card(approval_id)
        if card is None:
            raise DispatchFailure("its decision card could not be read")
        link = deploy_link(approval_id)
        return CardNotice(approval_id, link, f"{self._public_base_url}{link}", card)


def _approved(state: SetUpState) -> ApprovedSetUp:
    request, status = state.request, state.status
    assert isinstance(status, Approved)
    return ApprovedSetUp(
        request.id,
        request.drafted_id,
        request.revision,
        request.digest,
        status.approvers,
        request.parties,
    )


def _job_state(row: Mapping[str, Any] | None) -> Literal["waiting", "done", "failed"]:
    if row is None or (row["done_at"] is None and row["gave_up_at"] is None):
        return "waiting"
    return "done" if row["done_at"] is not None else "failed"


async def _waits(uow: UnitOfWork, request: SetUpRequest) -> bool:
    """Whether it still waits for an Approver, the first or the second."""
    return isinstance(approval_status(request, await _decisions(uow, request.id)), Open)


def _policy_json(policy: ApprovalPolicy) -> object:
    return json([{"label": step.label} for step in policy.steps])


def _next_step(request: SetUpRequest, decisions: Sequence[Decision]) -> int:
    status = approval_status(request, decisions)
    return status.next_step if isinstance(status, Open) else len(decisions)


async def _queue(
    uow: UnitOfWork,
    approval_id: ApprovalId,
    kind: JobKind,
    at: datetime,
    step: int = 0,
    moment: Moment | Literal[""] = "",
) -> None:
    """Asks for a job, or for it again when it was done or given up before. Only a reminder names
    its step and which of the two it is."""
    await uow.conn.execute(
        "INSERT INTO orchestration.setup_jobs (approval_id, kind, next_at, step_index, moment)"
        " VALUES (%s, %s, %s, %s, %s)"
        " ON CONFLICT (approval_id, kind, step_index, moment) DO UPDATE"
        " SET next_at = EXCLUDED.next_at,"
        " attempt = 0, done_at = NULL, gave_up_at = NULL, error = NULL",
        (approval_id, kind, at, step, moment),
    )


async def _settle(
    uow: UnitOfWork,
    due: Due,
    tried: int,
    *,
    next_at: datetime | None = None,
    done_at: datetime | None = None,
    gave_up_at: datetime | None = None,
    error: str | None = None,
) -> None:
    """Keeps what came of a reminder's try, only while the job still holds the lease it took."""
    await uow.conn.execute(
        "UPDATE orchestration.setup_jobs SET next_at = COALESCE(%s, next_at), done_at = %s,"
        " gave_up_at = %s, error = %s WHERE approval_id = %s AND kind = 'remind'"
        " AND step_index = %s AND moment = %s AND attempt = %s",
        (next_at, done_at, gave_up_at, error, due.approval_id, due.step, due.moment, tried),
    )


def _row_request(row: Mapping[str, Any]) -> SetUpRequest:
    return SetUpRequest(
        id=ApprovalId(row["approval_id"]),
        drafted_id=row["drafted_id"],
        revision=int(row["revision"]),
        digest=Digest(row["digest"]),
        name=row["name"],
        in_short=row["in_short"],
        policy=ApprovalPolicy(
            tuple(ApprovalStep(str(s["label"]), AnyApprover()) for s in row["policy"])
        ),
        parties=frozenset(UserId(p) for p in row["parties"]),
        sent_by=UserId(row["sent_by"]),
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        ended=None if row["ended"] is None else ENDED_AS[row["ended"]],
        asked_again_at=row["asked_again_at"],
        remind_after=row["remind_after"],
    )


COLUMNS: Final = (
    "approval_id, drafted_id, revision, digest, name, in_short, policy, parties, sent_by,"
    " created_at, expires_at, ended, asked_again_at, remind_after"
)


async def _request(
    uow: UnitOfWork, approval_id: ApprovalId, lock: bool = False
) -> SetUpRequest | None:
    row = await (
        await uow.conn.execute(
            f"SELECT {COLUMNS} FROM orchestration.setup_requests WHERE approval_id = %s"
            + (" FOR UPDATE" if lock else ""),
            (approval_id,),
        )
    ).fetchone()
    return None if row is None else _row_request(row)


async def _requests_of(uow: UnitOfWork, drafted_id: str, lock: bool = False) -> list[SetUpRequest]:
    rows = await (
        await uow.conn.execute(
            f"SELECT {COLUMNS} FROM orchestration.setup_requests WHERE drafted_id = %s"
            " ORDER BY created_at, approval_id" + (" FOR UPDATE" if lock else ""),
            (drafted_id,),
        )
    ).fetchall()
    return [_row_request(row) for row in rows]


async def _decisions(uow: UnitOfWork, approval_id: ApprovalId) -> list[Decision]:
    rows = await (
        await uow.conn.execute(
            "SELECT approval_id, step_index, by, verdict, seen_digest, at, reason, answered_in"
            " FROM orchestration.setup_decisions WHERE approval_id = %s ORDER BY step_index",
            (approval_id,),
        )
    ).fetchall()
    return [
        Decision(
            ApprovalId(row["approval_id"]),
            int(row["step_index"]),
            UserId(row["by"]),
            Verdict(row["verdict"]),
            Digest(row["seen_digest"]),
            row["at"],
            REASONS_NOW.get(row["reason"], row["reason"]),
            row["answered_in"],
        )
        for row in rows
    ]


async def _insert_decision(uow: UnitOfWork, decision: Decision) -> None:
    await uow.conn.execute(
        "INSERT INTO orchestration.setup_decisions (approval_id, step_index, by, verdict,"
        " seen_digest, at, reason) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            decision.approval_id,
            decision.step_index,
            decision.by,
            decision.verdict.value,
            decision.seen_digest,
            decision.at,
            decision.reason,
        ),
    )


async def _names(uow: UnitOfWork, ids: Iterable[UserId]) -> dict[UserId, str]:
    wanted = list(dict.fromkeys(ids))
    rows = await (
        await uow.conn.execute(
            "SELECT id, display FROM orchestration.people WHERE id = ANY(%s)", (wanted,)
        )
    ).fetchall()
    found = {UserId(row["id"]): str(row["display"]) for row in rows}
    return {user: found.get(user, "Someone") for user in wanted}
