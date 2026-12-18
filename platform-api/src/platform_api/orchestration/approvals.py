from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Literal, Protocol

from platform_api.shared import ApprovalId, Digest, Principal, ProposalId, Role, RunId, UserId


@dataclass(frozen=True)
class AnyApprover:
    pass


@dataclass(frozen=True)
class OneOf:
    users: frozenset[UserId]


type Eligibility = AnyApprover | OneOf


@dataclass(frozen=True)
class ApprovalStep:
    label: str
    eligible: Eligibility


@dataclass(frozen=True)
class ApprovalPolicy:
    steps: tuple[ApprovalStep, ...]

    def __post_init__(self) -> None:
        if not self.steps:
            raise ValueError("an approval policy needs at least one step")


class Ended(Enum):
    """How a request ended that nobody decided. Nobody answered by its expiry (ADR 0024), its
    workflow was deleted while it waited (ENGINE-PLAN D7), an update ended the shared run
    workflow it waited in (E11), or its drafted workflow was discarded while its set-up approval
    waited. A deploy approval also ends when its deploy ended without going live before anyone
    decided it (ADR 0061, amended 13 Dec 2026). Nothing is written either way."""

    EXPIRED = "expired"
    CANCELLED = "cancelled"
    CLOSED = "closed"
    WITHDRAWN = "withdrawn"
    DEPLOY_ENDED = "deploy_ended"


@dataclass(frozen=True)
class ApprovalRequest:
    id: ApprovalId
    run_id: RunId
    proposal_id: ProposalId
    digest: Digest
    policy: ApprovalPolicy
    parties: frozenset[UserId]
    expires_at: datetime | None = None
    """When it expires unanswered. A request made before ADR 0024's clock has none."""
    ended: Ended | None = None


class Gated(Protocol):
    """What the gate reads of a request: a run's, or a drafted workflow's set-up (ADR 0051). The
    rules below are the same for both."""

    @property
    def id(self) -> ApprovalId: ...

    @property
    def digest(self) -> Digest: ...

    @property
    def policy(self) -> ApprovalPolicy: ...

    @property
    def parties(self) -> frozenset[UserId]: ...

    @property
    def expires_at(self) -> datetime | None: ...

    @property
    def ended(self) -> Ended | None: ...


class Verdict(Enum):
    APPROVE = "approve"
    DECLINE = "decline"


type AnsweredIn = Literal["app", "practice_drawer"]


@dataclass(frozen=True)
class Decision:
    approval_id: ApprovalId
    step_index: int
    by: UserId
    verdict: Verdict
    seen_digest: Digest
    at: datetime
    reason: str | None = None
    """Why the Approver declined, when they gave a reason. Only a decline has one, and no rule
    reads it."""
    answered_in: AnsweredIn = "app"
    """Where the Portal says it was given (ADR 0075, section 5). Nothing proves it, so no rule
    reads it."""


@dataclass(frozen=True)
class Open:
    next_step: int


@dataclass(frozen=True)
class Approved:
    approvers: tuple[UserId, ...]


@dataclass(frozen=True)
class Declined:
    by: UserId
    step: int


class DecisionFault(Enum):
    CONFLICTING_DECISIONS = "conflicting_decisions"
    STALE_DIGEST = "stale_digest"
    OWN_WORK = "own_work"
    SAME_PERSON_TWICE = "same_person_twice"


@dataclass(frozen=True)
class Invalid:
    fault: DecisionFault


@dataclass(frozen=True)
class Closed:
    """Ended undecided. It takes no decision after that, so it never approves itself."""

    ended: Ended


type ApprovalStatus = Open | Approved | Declined | Invalid | Closed


def _recorded(request: Gated, decisions: Iterable[Decision]) -> frozenset[Decision]:
    return frozenset(d for d in decisions if d.approval_id == request.id)


def _fault(request: Gated, recorded: frozenset[Decision]) -> DecisionFault | None:
    steps = [d.step_index for d in recorded]
    if len(set(steps)) < len(steps):
        return DecisionFault.CONFLICTING_DECISIONS
    if any(d.seen_digest != request.digest for d in recorded):
        return DecisionFault.STALE_DIGEST
    if any(d.by in request.parties for d in recorded):
        return DecisionFault.OWN_WORK
    deciders = [d.by for d in recorded]
    if len(set(deciders)) < len(deciders):
        return DecisionFault.SAME_PERSON_TWICE
    return None


def approval_status(request: Gated, decisions: Iterable[Decision]) -> ApprovalStatus:
    recorded = _recorded(request, decisions)
    fault = _fault(request, recorded)
    if fault is not None:
        return Invalid(fault)
    if request.ended is not None:
        return Closed(request.ended)
    by_step = {d.step_index: d for d in recorded}
    approvers: list[UserId] = []
    for index in range(len(request.policy.steps)):
        decision = by_step.get(index)
        if decision is None:
            return Open(index)
        if decision.verdict is Verdict.DECLINE:
            return Declined(decision.by, index)
        approvers.append(decision.by)
    return Approved(tuple(approvers))


class Refusal(Enum):
    INVALID_DECISIONS = "invalid_decisions"
    NOT_OPEN = "not_open"
    WRONG_STEP = "wrong_step"
    NOT_AN_APPROVER = "not_an_approver"
    OWN_WORK = "own_work"
    DECIDED_EARLIER_STEP = "decided_earlier_step"
    NOT_ELIGIBLE = "not_eligible"
    STALE_DIGEST = "stale_digest"
    LIVE_CHECK = "live_check"
    """The gate's rules never give it. The live check at an Approver's yes does, when a write of
    the waiting run no longer fits, its system didn't answer or refused the key, or the check
    couldn't finish (ADR 0067, section 6). The refusal carries the words that say which."""


@dataclass(frozen=True)
class Recorded:
    decision: Decision


@dataclass(frozen=True)
class AlreadyRecorded:
    decision: Decision


@dataclass(frozen=True)
class Refused:
    reason: Refusal


def _eligible(step: ApprovalStep, user: UserId) -> bool:
    match step.eligible:
        case AnyApprover():
            return True
        case OneOf(users):
            return user in users


def _refusal(
    request: Gated,
    recorded: frozenset[Decision],
    status: ApprovalStatus,
    principal: Principal,
    step_index: int,
) -> Refusal | None:
    if isinstance(status, Invalid):
        return Refusal.INVALID_DECISIONS
    if not isinstance(status, Open):
        return Refusal.NOT_OPEN
    if step_index != status.next_step:
        return Refusal.WRONG_STEP
    if Role.APPROVER not in principal.roles:
        return Refusal.NOT_AN_APPROVER
    if principal.user_id in request.parties:
        return Refusal.OWN_WORK
    if any(decision.by == principal.user_id for decision in recorded):
        return Refusal.DECIDED_EARLIER_STEP
    if not _eligible(request.policy.steps[step_index], principal.user_id):
        return Refusal.NOT_ELIGIBLE
    return None


def why_not(request: Gated, decisions: Iterable[Decision], principal: Principal) -> Refusal | None:
    recorded = _recorded(request, decisions)
    status = approval_status(request, recorded)
    if isinstance(status, Invalid):
        return Refusal.INVALID_DECISIONS
    if not isinstance(status, Open):
        return Refusal.NOT_OPEN
    return _refusal(request, recorded, status, principal, status.next_step)


def decide(
    request: Gated,
    decisions: Iterable[Decision],
    principal: Principal,
    step_index: int,
    verdict: Verdict,
    seen_digest: Digest,
    now: datetime,
) -> Recorded | AlreadyRecorded | Refused:
    recorded = _recorded(request, decisions)
    for earlier in recorded:
        if (
            earlier.step_index == step_index
            and earlier.by == principal.user_id
            and earlier.verdict is verdict
        ):
            return AlreadyRecorded(earlier)
    if request.expires_at is not None and now >= request.expires_at:
        # The tick ends the request within seconds. Until then a yes or a no is refused here, so
        # the records never hold a decision the expiry outran (ADR 0024).
        return Refused(Refusal.NOT_OPEN)
    reason = _refusal(request, recorded, approval_status(request, recorded), principal, step_index)
    if reason is not None:
        return Refused(reason)
    if seen_digest != request.digest:
        return Refused(Refusal.STALE_DIGEST)
    return Recorded(Decision(request.id, step_index, principal.user_id, verdict, seen_digest, now))
