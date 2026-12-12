"""What platform-api does when the Power Automate flow calls back after an Approver pressed
Approve and deploy in their own Teams chat (DG-S3).

The flow can't sign anything, so two things prove a call: the flow key, a static secret in a
header, and the ticket, an opaque random token the platform made for one card and one person.
The platform keeps only the ticket's SHA-256 with what it was made for, so a store that leaks
holds no working ticket. check() runs the steps in a fixed order and fails closed. It reads and
writes only through the callables it is given.
"""

import hashlib
import hmac
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Final, Protocol, cast

from cards import SUBMIT_ID

from platform_api.orchestration.approvals import (
    AlreadyRecorded,
    ApprovalStatus,
    Approved,
    Closed,
    Declined,
    Ended,
    Open,
    Recorded,
    Refusal,
    Refused,
)
from platform_api.orchestration.people import Person
from platform_api.orchestration.teams import inert
from platform_api.orchestration.write_actions import listed, one_line
from platform_api.shared import ApprovalId, Digest, Principal, UserId

FLOW_KEY_HEADER: Final = "X-Wab-Flow-Key"
NAME_LIMIT: Final = 80


class CallbackVerdict(StrEnum):
    APPROVED = "approved"
    ALREADY = "already"
    UNSIGNED = "unsigned"
    UNKNOWN_TICKET = "unknown_ticket"
    WRONG_TENANT = "wrong_tenant"
    UNKNOWN_PERSON = "unknown_person"
    WRONG_PERSON = "wrong_person"
    OWN_WORK = "own_work"
    NOT_AN_APPROVER = "not_an_approver"
    REPLAY = "replay"
    EXPIRED = "expired"
    WITHDRAWN = "withdrawn"
    REPLACED = "replaced"
    DECIDED = "decided"
    STALE = "stale"
    OTHER = "other"


COULD_NOT_CHECK: Final = "AI Workflow Builder couldn’t check this answer. Open it there to decide."

ANSWERS: Final[Mapping[CallbackVerdict, tuple[int, str]]] = {
    CallbackVerdict.APPROVED: (200, "Approved by {name}. It goes live once its real test passes."),
    CallbackVerdict.ALREADY: (200, "You approved this already."),
    CallbackVerdict.UNSIGNED: (401, COULD_NOT_CHECK),
    CallbackVerdict.UNKNOWN_TICKET: (401, COULD_NOT_CHECK),
    CallbackVerdict.WRONG_TENANT: (403, COULD_NOT_CHECK),
    CallbackVerdict.UNKNOWN_PERSON: (403, "You aren’t on AI Workflow Builder’s People list."),
    CallbackVerdict.WRONG_PERSON: (403, "This card was sent to someone else."),
    CallbackVerdict.OWN_WORK: (403, "You can’t approve this, because it is your own work."),
    CallbackVerdict.NOT_AN_APPROVER: (403, "Only an Approver can approve this."),
    CallbackVerdict.REPLAY: (409, "{state}"),
    CallbackVerdict.EXPIRED: (409, "Nobody answered in time"),
    CallbackVerdict.WITHDRAWN: (409, "Withdrawn before an answer"),
    CallbackVerdict.REPLACED: (409, "Changed before an answer"),
    CallbackVerdict.DECIDED: (409, "{decided}"),
    CallbackVerdict.STALE: (
        409,
        "This version changed. Open it in AI Workflow Builder to see the new one.",
    ),
    CallbackVerdict.OTHER: (409, "Open it in AI Workflow Builder to see where it stands."),
}
"""Each verdict's HTTP status and the words the flow posts back to the chat. {name} is the
Approver, {decided} who decided, and {state} the request's own words now."""

REFUSED_AS: Final[Mapping[Refusal, CallbackVerdict]] = {
    Refusal.OWN_WORK: CallbackVerdict.OWN_WORK,
    Refusal.NOT_AN_APPROVER: CallbackVerdict.NOT_AN_APPROVER,
    Refusal.STALE_DIGEST: CallbackVerdict.STALE,
}
ENDED_AS: Final[Mapping[Ended, CallbackVerdict]] = {
    Ended.EXPIRED: CallbackVerdict.EXPIRED,
    Ended.WITHDRAWN: CallbackVerdict.WITHDRAWN,
    Ended.CANCELLED: CallbackVerdict.REPLACED,
}


@dataclass(frozen=True)
class TicketRow:
    """What the platform keeps for one card it sent to one person."""

    tid_hash: str
    approval_id: ApprovalId
    person_id: UserId
    email: str
    oid: str | None
    digest: Digest
    issued_at: datetime
    used_at: datetime | None = None
    verdict: CallbackVerdict | None = None


def ticket_hash(ticket: str) -> str:
    return hashlib.sha256(ticket.encode()).hexdigest()


def issue_ticket(
    approval_id: ApprovalId, person: Person, digest: Digest, now: datetime
) -> tuple[str, TicketRow]:
    """A new ticket, which goes to the flow, and the row the platform keeps."""
    ticket = secrets.token_urlsafe(32)
    row = TicketRow(
        ticket_hash(ticket),
        approval_id,
        person.id,
        person.email.lower(),
        person.entra_oid,
        digest,
        now,
    )
    return ticket, row


class Tickets(Protocol):
    async def find(self, tid_hash: str) -> TicketRow | None: ...

    async def spend(self, tid_hash: str, at: datetime, verdict: CallbackVerdict) -> bool:
        """Marks the ticket used, with its verdict. False when it was used already."""
        ...


class MemoryTickets:
    def __init__(self) -> None:
        self.rows: dict[str, TicketRow] = {}

    def add(self, row: TicketRow) -> None:
        self.rows[row.tid_hash] = row

    async def find(self, tid_hash: str) -> TicketRow | None:
        return self.rows.get(tid_hash)

    async def spend(self, tid_hash: str, at: datetime, verdict: CallbackVerdict) -> bool:
        row = self.rows[tid_hash]
        if row.used_at is not None:
            return False
        self.rows[tid_hash] = replace(row, used_at=at, verdict=verdict)
        return True


class PeopleLookup(Protocol):
    async def by_oid(self, oid: str) -> Person | None:
        """The person on the list this Entra object id is bound to."""
        ...

    async def unbound_by_email(self, email: str) -> Person | None:
        """The person on the list with this email, ignoring case, whose record no Entra account
        is bound to yet. Sign-in binds a record the same way (PeopleStore.bind)."""
        ...


@dataclass(frozen=True)
class Standing:
    """A request as it stands now, for the words of an answer that decided nothing."""

    status: ApprovalStatus
    expires_at: datetime | None
    names: Mapping[UserId, str]


type GateAnswer = Recorded | AlreadyRecorded | Refused | None
"""The gate's answer, or None when there is no such request."""
type Decide = Callable[[ApprovalId, Principal, Digest, datetime], Awaitable[GateAnswer]]
type Stand = Callable[[ApprovalId], Awaitable[Standing | None]]


@dataclass(frozen=True)
class Checked:
    verdict: CallbackVerdict
    status: int
    answer: str
    who: UserId | None
    tid: str | None
    """The start of the ticket's hash, for the log. Never the ticket."""

    def as_json(self) -> dict[str, str]:
        return {"verdict": self.verdict.value, "answer": self.answer}


def _shown(name: str) -> str:
    return one_line(inert(name), NAME_LIMIT)


def _checked(
    verdict: CallbackVerdict,
    who: UserId | None = None,
    tid: str | None = None,
    *,
    name: str = "",
    decided: str = "",
    state: str = "",
) -> Checked:
    status, words = ANSWERS[verdict]
    return Checked(verdict, status, words.format(name=name, decided=decided, state=state), who, tid)


def _field(obj: object, key: str) -> object:
    return cast(dict[str, object], obj).get(key) if isinstance(obj, dict) else None


def _text(obj: object, key: str) -> str | None:
    value = _field(obj, key)
    return value if isinstance(value, str) and value else None


async def _resolve(people: PeopleLookup, responder: object) -> Person | None:
    oid = _text(responder, "objectId")
    if oid is not None and (person := await people.by_oid(oid)) is not None:
        return person
    for email in (_text(responder, "email"), _text(responder, "userPrincipalName")):
        if email is not None and (person := await people.unbound_by_email(email)) is not None:
            return person
    return None


def _decided_words(standing: Standing | None) -> str:
    def name(person: UserId) -> str:
        return _shown(standing.names.get(person, "a colleague")) if standing else ""

    match standing:
        case Standing(status=Approved(approvers)):
            return f"Approved by {listed([name(a) for a in approvers])}"
        case Standing(status=Declined(by)):
            return f"Declined by {name(by)}"
        case _:
            return ""


def standing_verdict(standing: Standing | None, now: datetime) -> CallbackVerdict:
    match standing:
        case Standing(status=Closed(ended)) if ended in ENDED_AS:
            return ENDED_AS[ended]
        case Standing(status=Approved() | Declined()):
            return CallbackVerdict.DECIDED
        case Standing(status=Open(), expires_at=datetime() as expires) if now >= expires:
            return CallbackVerdict.EXPIRED
        case _:
            return CallbackVerdict.OTHER


async def _state_words(stand: Stand, approval_id: ApprovalId, now: datetime) -> str:
    standing = await stand(approval_id)
    return _checked(standing_verdict(standing, now), decided=_decided_words(standing)).answer


async def _gate_verdict(
    outcome: GateAnswer, stand: Stand, approval_id: ApprovalId, now: datetime
) -> tuple[CallbackVerdict, str]:
    match outcome:
        case Recorded():
            return CallbackVerdict.APPROVED, ""
        case AlreadyRecorded():
            return CallbackVerdict.ALREADY, ""
        case Refused(Refusal.NOT_OPEN):
            standing = await stand(approval_id)
            return standing_verdict(standing, now), _decided_words(standing)
        case Refused(reason):
            return REFUSED_AS.get(reason, CallbackVerdict.OTHER), ""
        case None:
            return CallbackVerdict.OTHER, ""


async def check(
    flow_key: str | None,
    body: object,
    *,
    expected_flow_key: str,
    tenant_id: str,
    people: PeopleLookup,
    tickets: Tickets,
    decide: Decide,
    stand: Stand,
    now: datetime,
) -> Checked:
    if flow_key is None or not hmac.compare_digest(flow_key.encode(), expected_flow_key.encode()):
        return _checked(CallbackVerdict.UNSIGNED)
    ticket = _text(body, "ticket")
    row = None if ticket is None else await tickets.find(ticket_hash(ticket))
    if row is None:
        return _checked(CallbackVerdict.UNKNOWN_TICKET)
    tid = row.tid_hash[:12]
    responder = _field(body, "responder")
    if _text(responder, "tenantId") != tenant_id:
        return _checked(CallbackVerdict.WRONG_TENANT, tid=tid)
    person = await _resolve(people, responder)
    if person is None:
        return _checked(CallbackVerdict.UNKNOWN_PERSON, tid=tid)
    if person.id != row.person_id:
        return _checked(CallbackVerdict.WRONG_PERSON, person.id, tid)
    if row.used_at is not None:
        state = await _state_words(stand, row.approval_id, now)
        return _checked(CallbackVerdict.REPLAY, person.id, tid, state=state)
    if _text(body, "submitActionId") != SUBMIT_ID:
        return _checked(CallbackVerdict.OTHER, person.id, tid)
    outcome = await decide(row.approval_id, person.principal, row.digest, now)
    verdict, decided = await _gate_verdict(outcome, stand, row.approval_id, now)
    if not await tickets.spend(row.tid_hash, now, verdict):
        state = await _state_words(stand, row.approval_id, now)
        return _checked(CallbackVerdict.REPLAY, person.id, tid, state=state)
    return _checked(verdict, person.id, tid, name=_shown(person.display), decided=decided)
