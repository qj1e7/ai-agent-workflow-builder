"""The decision card of a run that waits at Ask an Approver (ADR 0075): each change it proposes,
the steps that come next, what it read and how many records, in finished lines. What the agents
wrote goes only in the card's AI summary. Pure."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from zoneinfo import ZoneInfo

from platform_api.decision_card import (
    NOBODY_ANSWERED,
    NOTHING_HAPPENED,
    CantCount,
    DecisionCard,
    DecisionLine,
    EndedUnanswered,
    GateAnswer,
    Request,
    SaidNo,
    SaidYes,
    Standing,
    Waiting,
    approved_first,
    counted,
    decision_card,
    each,
    line,
    moment,
    opening,
    own_work,
    row,
    theirs,
)
from platform_api.orchestration.approvals import (
    ApprovalStatus,
    Approved,
    Closed,
    DecisionFault,
    Declined,
    Ended,
    Invalid,
    Open,
)
from platform_api.orchestration.dispatch import AskedStep
from platform_api.orchestration.n8n_calls import Asked
from platform_api.orchestration.runs import (
    Acting,
    AwaitingApproval,
    Expired,
    Failed,
    Lost,
    Outcome,
    Pending,
    Proposed,
    Rejected,
    RunState,
    Skipped,
    Succeeded,
    Working,
    WriteDone,
    records_words,
)
from platform_api.orchestration.step_counts import records_held

READ_SHOWN: Final = 3
"""The items a card shows of what the run read. The approval page shows them all."""
PASSES_THEM_ON: Final = "Approving passes them on to the next steps."
PAGE_SHOWS_ALL: Final = "The approval page shows each one in full."
NOTHING_WRITTEN_UNTIL: Final = "Nothing is written until an Approver approves it."
WAITS_FOR_ONE: Final = "The run goes on only after an Approver approves it."
TWO_APPROVE: Final = "Two different Approvers decide, one after the other."
ANY_APPROVER: Final = "Any Approver who is not part of this run."
NEXT_STEPS: Final = "approve its next steps"
ENDED: Final[dict[Ended, str]] = {
    Ended.EXPIRED: NOBODY_ANSWERED,
    Ended.CANCELLED: "Deleted before an answer.",
    Ended.CLOSED: "Closed by an update before an answer.",
    Ended.WITHDRAWN: "Withdrawn before an answer.",
    Ended.DEPLOY_ENDED: "Cancelled before an answer.",
}
CANT_COUNT: Final[dict[DecisionFault, str]] = {
    DecisionFault.CONFLICTING_DECISIONS: "Two different answers are recorded for one step.",
    DecisionFault.STALE_DIGEST: "An answer on record is for a different version of the request.",
    DecisionFault.OWN_WORK: "Someone answered it who can’t decide, because it is their own work.",
    DecisionFault.SAME_PERSON_TWICE: "The same person answered twice.",
}


@dataclass(frozen=True)
class RunAsked:
    """What a run's card says, with each person by name."""

    name: str
    whose: str
    """Who set the workflow up."""
    started_by: str | None
    """None when its schedule started it."""
    started_at: datetime
    parties: tuple[str, ...]
    """Everyone whose own work the run is, so who can't decide it."""
    changes: tuple[str, ...]
    """Each change it proposes, as one line."""
    asked: Asked
    not_checked: tuple[str, ...]
    found: str
    """What the agents wrote. It goes nowhere but the AI summary."""
    steps: tuple[AskedStep, ...]
    answers: tuple[GateAnswer, ...]
    expires_at: datetime | None
    status: ApprovalStatus
    run: RunState
    zone: ZoneInfo
    kept: bool = False
    """The card is kept as it was sent, as in Teams, so it leaves out what is still under way."""


def run_card(run: RunAsked) -> DecisionCard:
    request = Request(
        asks="run",
        asked_at=run.started_at,
        expires_at=run.expires_at,
        needs=len(run.steps),
        answers=run.answers,
        standing=_standing(run),
        zone=run.zone,
    )
    approve = f"approve {counted(len(run.changes), 'change')}" if run.changes else NEXT_STEPS
    guards = [line("“", theirs(g.block), "”: ", theirs(g.words)) for g in run.asked.guards]
    return decision_card(
        line(theirs(run.name), f": {approve}"),
        [
            *row("asked_by", "Asked by", _asked_by(run)),
            *row("happens", "Changes", (line(theirs(c)) for c in run.changes)),
            *row("happens", "Next steps", guards),
            *row("read", "What the run read", _read(run.asked)),
            *row("records", "Records", [_records(run)]),
            *row("not_checked", "Not checked", [_not_checked(run)]),
            *row("who_decides", "Who decides", _who_decides(run, request)),
        ],
        request,
        run.found,
    )


def _standing(run: RunAsked) -> Standing:
    match run.status:
        case Open():
            return Waiting()
        case Invalid(fault):
            return CantCount(CANT_COUNT[fault])
        case Approved():
            return SaidYes(_since(run.run, run.kept))
        case Declined():
            return SaidNo()
        case Closed(ended):
            return EndedUnanswered(line(f"{ENDED[ended]} {NOTHING_HAPPENED['run']}"))


def _since(state: RunState, kept: bool) -> DecisionLine:
    """What the run did after the last yes, as its own page says it."""
    match state:
        case Pending() | Working() | Proposed() | AwaitingApproval() | Acting():
            return [] if kept else line("The run is going on.")
        case Succeeded(outcome=outcome, written=written):
            if outcome is Outcome.MAY_HAVE_CHANGED:
                return line("May have changed data in another system.")
            return _written(written)
        case Lost():
            return line(
                f"The run stopped before it could make the change. {NOTHING_HAPPENED['run']}"
            )
        case Failed() | Skipped():
            return line("The run stopped.")
        case Rejected():
            return line("An Approver declined a later step.")
        case Expired():
            return line("Nobody answered a later step in time.")


def _written(written: tuple[WriteDone, ...]) -> DecisionLine:
    if not written:
        return line("Changed nothing.")
    did = "created" if all(w.operation == "create_ticket" for w in written) else "written"
    return line(*each([w.external_reference for w in written]), f" {did}.")


def _asked_by(run: RunAsked) -> Iterable[DecisionLine]:
    when = moment(run.started_at, run.zone)
    if run.started_by is None:
        yield line(f"Its schedule started it on {when}.")
    else:
        yield line(opening(run.started_by), f" started it on {when}.")
    yield line(opening(run.whose), " set it up.")
    yield own_work(run.parties)


def _read(asked: Asked) -> Iterable[DecisionLine]:
    if not asked.items:
        return []
    return [
        line(f"{counted(len(asked.items), 'item')}. {PASSES_THEM_ON}"),
        *(line(theirs(item)) for item in asked.item_lines[:READ_SHOWN]),
        line(PAGE_SHOWS_ALL),
    ]


def _records(run: RunAsked) -> DecisionLine:
    if run.asked.counted is not None:
        return line(theirs(run.asked.counted.why))
    held = records_held(run.asked.guards, len(run.changes), len(run.asked.items))
    return line(f"{records_words(held)}.") if held else []


def _not_checked(run: RunAsked) -> DecisionLine:
    if not run.not_checked:
        return []
    return line("The run couldn’t check ", *each(run.not_checked), ".")


def _who_decides(run: RunAsked, request: Request) -> Iterable[DecisionLine]:
    if len(run.steps) > 1:
        yield line(TWO_APPROVE)
        for number, step in enumerate(run.steps, 1):
            who = each(step.who, "or") if step.who else line("any Approver")
            yield line(f"{number}. ", theirs(step.label), ": ", *who, ".")
    else:
        yield line(NOTHING_WRITTEN_UNTIL if run.changes else WAITS_FOR_ONE)
        for step in run.steps:
            yield line(*each(step.who, "or"), ".") if step.who else line(ANY_APPROVER)
    yield approved_first(request)
