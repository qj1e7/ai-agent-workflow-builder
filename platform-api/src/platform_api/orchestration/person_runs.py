from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal, Protocol

from platform_api.monitoring import CanRetry, RetryCheck, RunFailedData
from platform_api.orchestration.approvals import (
    ApprovalRequest,
    Decision,
    Ended,
    Open,
    Refusal,
    Verdict,
    approval_status,
    why_not,
)
from platform_api.orchestration.questions import Question, requester_of
from platform_api.orchestration.runs import AwaitingApproval, Expired, Failed, Rejected, failed_data
from platform_api.orchestration.store import RunRecord
from platform_api.orchestration.write_actions import Proposal
from platform_api.shared import ApprovalId, Principal, Role, RunId, UseCaseId, UserId
from platform_api.wire import Trigger

CHANGES_SHOWN = 3


@dataclass(frozen=True)
class Change:
    connector: str
    operation: str
    title: str | None


@dataclass(frozen=True)
class RunFacts:
    run_id: RunId
    use_case_id: UseCaseId
    use_case_name: str
    started_by: UserId
    trigger: Trigger
    started_at: datetime


@dataclass(frozen=True)
class Ask:
    run: RunFacts
    approval_id: ApprovalId
    step: int
    steps: int
    step_label: str
    changes: int
    first_changes: tuple[Change, ...]
    expires_at: datetime | None


type Because = Literal["started", "retried", "owns", "decided_earlier"]


@dataclass(frozen=True)
class Waiting:
    run: RunFacts
    step: int
    steps: int
    because: Because


@dataclass(frozen=True)
class Stopped:
    run: RunFacts
    stopped_at: datetime
    failure: RunFailedData
    """The stop, as its run_failed event records it."""
    retry: RetryCheck | None
    """The check the retry press would make now. None when it wasn't made, which offers no
    Retry."""

    @property
    def retryable(self) -> bool:
        return isinstance(self.retry, CanRetry)


@dataclass(frozen=True)
class DeclinedTest:
    run: RunFacts
    declined_at: datetime
    declined_by: UserId
    reason: str | None


@dataclass(frozen=True)
class QuestionForYou:
    run: RunFacts
    question: Question


@dataclass(frozen=True)
class UnansweredRun:
    run: RunFacts
    approval_id: ApprovalId
    ended_at: datetime


@dataclass(frozen=True)
class PersonRuns:
    asks: tuple[Ask, ...]
    waiting: tuple[Waiting, ...]
    stopped: tuple[Stopped, ...]
    declined: tuple[DeclinedTest, ...]
    """An Operator's own test runs that an Approver declined, while each is the newest run of its
    workflow. A new run of the workflow takes it off the list."""
    questions: tuple[QuestionForYou, ...]
    """Questions on the requests this person made that wait for their answer, while each request
    waits for a yes."""
    unanswered: tuple[UnansweredRun, ...] = ()
    """The newest request this person made of each workflow that ended with no answer, until they
    ask again or put it away (ADR 0076)."""


class OpenRun(Protocol):
    @property
    def record(self) -> RunRecord: ...

    @property
    def proposal(self) -> Proposal | None: ...

    @property
    def approval(self) -> ApprovalRequest | None: ...

    @property
    def decisions(self) -> tuple[Decision, ...]: ...

    @property
    def retry(self) -> RetryCheck | None: ...


def _facts(record: RunRecord) -> RunFacts:
    return RunFacts(
        run_id=record.run_id,
        use_case_id=record.spec.use_case_id,
        use_case_name=record.spec.use_case_name,
        started_by=record.started_by,
        trigger=record.spec.trigger,
        started_at=record.started_at,
    )


def _changes(proposal: Proposal) -> tuple[Change, ...]:
    return tuple(
        Change(
            connector=action.connector,
            operation=action.operation,
            title=title if isinstance(title := action.fields.get("title"), str) else None,
        )
        for action in proposal.actions[:CHANGES_SHOWN]
    )


def _because(record: RunRecord, viewer: UserId) -> Because:
    if viewer == record.started_by:
        return "started"
    if viewer in record.retried_by:
        return "retried"
    if viewer == record.spec.owner:
        return "owns"
    return "decided_earlier"


def _waiting_or_ask(run: OpenRun, viewer: Principal) -> Ask | Waiting | None:
    request, proposal = run.approval, run.proposal
    assert request is not None and proposal is not None
    status = approval_status(request, run.decisions)
    if not isinstance(status, Open):
        return None
    step = status.next_step
    steps = len(request.policy.steps)
    reason = why_not(request, run.decisions, viewer)
    if reason is None:
        return Ask(
            run=_facts(run.record),
            approval_id=request.id,
            step=step,
            steps=steps,
            step_label=request.policy.steps[step].label,
            changes=len(proposal.actions),
            first_changes=_changes(proposal),
            expires_at=request.expires_at,
        )
    if viewer.user_id in request.parties or reason is Refusal.DECIDED_EARLIER_STEP:
        return Waiting(_facts(run.record), step, steps, _because(run.record, viewer.user_id))
    return None


def _stopped(run: OpenRun, state: Failed, viewer: Principal) -> Stopped | None:
    record = run.record
    if Role.OPERATOR not in viewer.roles or viewer.user_id not in record.parties:
        return None
    return Stopped(
        run=_facts(record),
        stopped_at=record.updated_at,
        failure=failed_data(state.stage, state.failure, state.resume),
        retry=run.retry,
    )


def _declined_test(run: OpenRun, state: Rejected, viewer: Principal) -> DeclinedTest | None:
    record = run.record
    own_test = record.spec.test and record.started_by == viewer.user_id
    if not own_test or Role.OPERATOR not in viewer.roles:
        return None
    decline = next(
        (d for d in run.decisions if d.step_index == state.step and d.verdict is Verdict.DECLINE),
        None,
    )
    if decline is None:
        return None
    return DeclinedTest(_facts(record), decline.at, state.by, decline.reason)


def _questions_for(
    run: OpenRun, viewer: Principal, asked: Iterable[Question]
) -> list[QuestionForYou]:
    record, request = run.record, run.approval
    assert request is not None
    if requester_of(record.spec, record.started_by) != viewer.user_id:
        return []
    if not isinstance(approval_status(request, run.decisions), Open):
        return []
    return [QuestionForYou(_facts(record), q) for q in asked if q.answer is None]


def _unanswered(run: OpenRun, viewer: Principal) -> UnansweredRun | None:
    record, request = run.record, run.approval
    assert request is not None
    if request.ended is not Ended.EXPIRED:
        return None
    if requester_of(record.spec, record.started_by) != viewer.user_id:
        return None
    return UnansweredRun(_facts(record), request.id, record.updated_at)


def runs_of(
    runs: Iterable[OpenRun],
    viewer: Principal,
    asked: Mapping[ApprovalId, tuple[Question, ...]],
) -> PersonRuns:
    asks: list[Ask] = []
    waiting: list[Waiting] = []
    stopped: list[Stopped] = []
    declined: list[DeclinedTest] = []
    questions: list[QuestionForYou] = []
    unanswered: list[UnansweredRun] = []
    for run in runs:
        match run.record.state:
            case AwaitingApproval(approval_id=approval_id):
                questions.extend(_questions_for(run, viewer, asked.get(approval_id, ())))
                match _waiting_or_ask(run, viewer):
                    case Ask() as ask:
                        asks.append(ask)
                    case Waiting() as wait:
                        waiting.append(wait)
                    case None:
                        pass
            case Failed() as failed:
                if (stop := _stopped(run, failed, viewer)) is not None:
                    stopped.append(stop)
            case Rejected() as rejected:
                if (test := _declined_test(run, rejected, viewer)) is not None:
                    declined.append(test)
            case Expired():
                if (asked_for := _unanswered(run, viewer)) is not None:
                    unanswered.append(asked_for)
            case _:
                pass
    return PersonRuns(
        tuple(asks),
        tuple(waiting),
        tuple(stopped),
        tuple(declined),
        tuple(questions),
        tuple(unanswered),
    )


def without_stops_of(runs: PersonRuns, off: Collection[UseCaseId]) -> PersonRuns:
    """This person's runs as Needs you lists them while a stopped run of the workflows `off` waits:
    one that starts no run until it is on again, as its Paused pill says, or a draft whose Deploy
    to live waits for an Approver, as its Waiting for approval pill says."""
    return replace(runs, stopped=tuple(s for s in runs.stopped if s.run.use_case_id not in off))


NeedsYouReason = Literal["approval", "stopped", "declined", "question", "unanswered"]


def workflows_needing_you(runs: PersonRuns) -> dict[UseCaseId, NeedsYouReason]:
    """The workflows this person's Needs you has a row for, each with one reason, the yes first.

    A workflow reads Needs you for the person exactly when Home lists one of these rows, whatever
    state the workflow is in."""
    found: dict[UseCaseId, NeedsYouReason] = {}
    found.update({u.run.use_case_id: "unanswered" for u in runs.unanswered})
    found.update({q.run.use_case_id: "question" for q in runs.questions})
    found.update({d.run.use_case_id: "declined" for d in runs.declined})
    found.update({s.run.use_case_id: "stopped" for s in runs.stopped})
    found.update({a.run.use_case_id: "approval" for a in runs.asks})
    return found
