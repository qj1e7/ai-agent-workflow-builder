"""The decision card of a deploy (ADR 0075): what its approval page's own facts say, in finished
lines. Each system's address and account come from the deploy record alone, and the changes, the
risk and the steps from code's reading of the version its digest binds. Pure."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final
from zoneinfo import ZoneInfo

from platform_api.builder.drafted_views import (
    AgainEvidenceView,
    ChangeEvidenceView,
    DeployApprovalFacts,
    DeployApprovalView,
    DeploySystemView,
    FixApproversView,
    FixEvidenceView,
)
from platform_api.builder.explain import ExplainFlag, ExplainTouch, Segment
from platform_api.builder.models import RiskReasonView
from platform_api.builder.workflow_report import NAMES_ITS_BLOCKS
from platform_api.decision_card import (
    NOBODY_ANSWERED,
    NOTHING_HAPPENED,
    CantCount,
    DecisionCard,
    DecisionLine,
    DecisionRow,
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
from platform_api.orchestration import (
    RiskLevel,
    ended_words,
)
from platform_api.shared import sentence

FOR_A_STOPPED_RUN: Final = "A fix for a run that stopped."
SAME_VERSION: Final = "The workflow itself didn’t change."
NEW_WORKFLOW: Final = "New workflow."
NO_VALUE_CHANGED: Final = "No value changed."
NO_SYSTEM: Final = "No system is recorded for it."
NO_RISK_LEVEL: Final = "Its risk level isn’t recorded."
NOTHING_RISKY: Final = "Nothing looks risky."
ONE_DECIDES: Final = "Nothing goes live until an Approver approves it."
TWO_DECIDE: Final = (
    "It deletes something or changes who has access, so two different Approvers decide, one after"
    " the other. Nothing goes live until both approve it."
)
WHO_CAN_DECIDE: Final = "Any Approver who is not part of this workflow."
BEING_DEPLOYED: Final = "It’s being deployed to live now."
DEPLOYED: Final = "Deployed to live. The check passed, so it’s live."
DID_NOT_FINISH: Final = "It didn’t finish going live."
RISK: Final[Mapping[RiskLevel, str]] = {
    "high": "High risk.",
    "normal": "Normal risk.",
    "reads_and_reports": "It only reads and reports.",
}


@dataclass(frozen=True)
class DeployAsked:
    """What the card says of the request that the page's other facts don't hold, with each
    person by name."""

    name: str
    """What it asks to deploy, as the request names it: "a change to Release check"."""
    whose: str | None
    """Whose workflow it is. None when nobody is on record for it."""
    parties: tuple[str, ...]
    """Everyone whose own work it is, so who can't decide it."""
    answers: tuple[GateAnswer, ...]
    zone: ZoneInfo
    cant_count: str | None = None
    """Why its recorded answers can't count. None for a request the gate can read."""
    kept: bool = False
    """The card is kept as it was sent, as in Teams, so it leaves out what is still under way."""


def with_card(facts: DeployApprovalFacts, asked: DeployAsked) -> DeployApprovalView:
    return DeployApprovalView(**dict(facts), card=deploy_card(facts, asked))


def deploy_card(facts: DeployApprovalFacts, asked: DeployAsked) -> DecisionCard:
    request = Request(
        asks="deploy",
        asked_at=facts.approval.sent_at,
        expires_at=facts.approval.expires_at,
        needs=facts.approval.approvers,
        answers=asked.answers,
        standing=_standing(facts, asked.kept)
        if asked.cant_count is None
        else CantCount(asked.cant_count),
        zone=asked.zone,
    )
    return decision_card(
        line(
            "Deploy to live: " if facts.again is None else "Deploy to live again: ",
            theirs(asked.name),
        ),
        [
            *row("asked_by", "Asked by", _asked_by(facts, asked)),
            *_happens(facts),
            *row("changed", "What changed", _changed(facts)),
            *row("risk", "Risk", _risk(facts)),
            *row("records", "Records", [_records(facts)]),
            *row("who_decides", "Who decides", _who_decides(request)),
        ],
        request,
    )


def _standing(facts: DeployApprovalFacts, kept: bool) -> Standing:
    nothing = NOTHING_HAPPENED["deploy"]
    match facts.approval.status:
        case "waiting":
            return Waiting()
        case "approved":
            return SaidYes(_since(facts, kept))
        case "declined":
            return SaidNo()
        case "expired":
            return EndedUnanswered(line(f"{NOBODY_ANSWERED} {nothing}"))
        case "replaced":
            return EndedUnanswered(line(f"Changed before an answer. {nothing}"))
        case "withdrawn":
            return EndedUnanswered(line(f"Withdrawn before an answer. {nothing}"))
        case "ended":
            why = None if facts.deploy is None else facts.deploy.words
            return EndedUnanswered(line("Cancelled before an answer. ", theirs(ended_words(why))))


def _since(facts: DeployApprovalFacts, kept: bool) -> DecisionLine:
    """What became of it after the last yes, as its own page says it."""
    if facts.after_yes is not None:
        if kept and facts.after_yes.state in ("approved", "testing"):
            return []
        return line(theirs(facts.after_yes.words))
    deploy = facts.deploy
    if deploy is None:
        return []
    if deploy.stuck and deploy.words is not None:
        return line(theirs(deploy.words))
    match deploy.state:
        case "on":
            return line(DEPLOYED)
        case "test_failed" | "failed" | "declined" | "withdrawn" | "expired":
            return line(theirs(ended_words(deploy.words or DID_NOT_FINISH)))
        case _:
            return [] if kept else line(BEING_DEPLOYED)


def _asked_by(facts: DeployApprovalFacts, asked: DeployAsked) -> Iterable[DecisionLine]:
    when = moment(facts.approval.sent_at, asked.zone)
    yield line(opening(facts.approval.sent_by), f" asked on {when}.")
    if facts.change is not None:
        yield line(opening(facts.change.made_by), " made the change in n8n.")
    if facts.fix is not None:
        yield line(opening(facts.fix.asked_by), " asked for the fix.")
        if facts.fix.made_by == "person":
            yield line(
                opening(facts.fix.answered_by or "a person"),
                " answered the question, and the platform made the change from the answer.",
            )
    if asked.whose is not None:
        yield line("It is ", theirs(asked.whose), "’s workflow.")
    yield own_work(asked.parties)


def _happens(facts: DeployApprovalFacts) -> list[DecisionRow]:
    """When it runs, what it does and what it changes, then each system with the address and the
    account its deploy record keeps."""
    report = facts.report
    glance = [(r.label, r.said) for r in report.glance] or [("Does", report.summary)]
    systems: list[DecisionLine] = []
    for said in map(_system, facts.systems or _unrecorded(report.touches)):
        if said not in systems:
            systems.append(said)
    return [
        *(r for label, said in glance for r in row("happens", label, [_words(said)])),
        *row("happens", "Systems", systems or [line(NO_SYSTEM)]),
    ]


def _words(said: Iterable[Segment]) -> DecisionLine:
    return line(*(theirs(s.text) if s.quoted else s.text for s in said))


def _unrecorded(touches: Iterable[ExplainTouch]) -> list[DeploySystemView]:
    """The systems the version uses, for a deploy record that describes none."""
    return [
        DeploySystemView(system=t.system, address=None, account=None)
        for t in touches
        if t.system is not None
    ]


def _system(system: DeploySystemView) -> DecisionLine:
    if system.said is not None:
        return line(theirs(system.said))
    if system.practice:
        where = line("a practice copy, not your real ", theirs(system.system))
    else:
        where = _place(system.address, system.account, "not recorded")
    return line(theirs(system.system), ": ", *where, ".")


def _place(address: str | None, account: str | None, missing: str) -> DecisionLine:
    """Where a system is and who the platform signs in as, with what is missing said."""
    match address, account:
        case None, None:
            return line(f"address and account {missing}")
        case None, str(who):
            return line(f"address {missing}, account ", theirs(who))
        case str(where), None:
            return line(theirs(where), f", account {missing}")
        case str(where), str(who):
            return line(theirs(where), " as ", theirs(who))


def _changed(facts: DeployApprovalFacts) -> Iterable[DecisionLine]:
    if facts.again is not None:
        return _moved(facts.again)
    if facts.fix is not None:
        return _fixed(facts.fix)
    if facts.change is not None:
        return _edited(facts.change)
    return [line(NEW_WORKFLOW)]


def _moved(again: AgainEvidenceView) -> Iterable[DecisionLine]:
    for moved in again.moved:
        yield line(
            theirs(moved.system),
            ": was ",
            *_place(moved.was_address, moved.was_account, "not recorded"),
            ", now ",
            *_place(moved.address, moved.account, "not known"),
            ".",
        )
    yield line(SAME_VERSION)


def _edited(change: ChangeEvidenceView) -> Iterable[DecisionLine]:
    return [line(theirs(said)) for said in change.changes] or [line(NO_VALUE_CHANGED)]


def _fixed(fix: FixEvidenceView) -> Iterable[DecisionLine]:
    """What differs from the version in use. A fix of a change leads with the change's edits,
    which no approval covered."""
    if fix.of_a_change is None:
        yield line(FOR_A_STOPPED_RUN)
    else:
        yield line(theirs(fix.of_a_change.words))
        yield from (line(theirs(said)) for said in fix.of_a_change.changes)
    if fix.cause is not None:
        yield line("The cause: ", theirs(fix.cause))
    yield from map(_approvers, fix.approvers)
    yield from (line(theirs(said)) for said in fix.changes)
    if not (fix.approvers or fix.changes):
        yield line(NO_VALUE_CHANGED)
    if fix.read_list is not None:
        yield line(theirs(fix.read_list))


def _approvers(step: FixApproversView) -> DecisionLine:
    def asks(count: int, above: int | None) -> str:
        when = "every time" if above is None else f"above {counted(above, 'record')}"
        return f"{counted(count, 'Approver')} {when}"

    before, after = asks(step.before, step.above_before), asks(step.after, step.above_after)
    return line("“", theirs(step.step), f"” asked {before}, and now asks {after}.")


def _risk(facts: DeployApprovalFacts) -> Iterable[DecisionLine]:
    needs, report = facts.needs, facts.report
    level = None if needs is None else needs.level
    if needs is None or level is None:
        yield line(NO_RISK_LEVEL)
    else:
        yield line(RISK[level])
        yield from map(_reason, needs.reasons)
    yield _not_connected(report.touches)
    yield from (_note(flag) for flag in report.flags if flag.clears == "note")
    if level == "reads_and_reports" and report.risky == 0 and facts.approval.approvers < 2:
        yield line(NOTHING_RISKY)


def _reason(reason: RiskReasonView) -> DecisionLine:
    words = sentence(reason.words)
    if reason.about is None:
        return line(words)
    if reason.because == "connected_by_a_party":
        return line(theirs(reason.about), f" {words}")
    return line("“", theirs(reason.about), f"” {words}")


def _not_connected(touches: Iterable[ExplainTouch]) -> DecisionLine:
    gone = [t for t in touches if t.not_connected and t.system is not None]
    if not gone:
        return []
    systems = list(dict.fromkeys(str(t.system) for t in gone))
    verb = "post" if all(t.action == "posts" for t in gone) else "change"
    return line(
        *each(systems),
        f" {'isn’t' if len(systems) == 1 else 'aren’t'} connected, so it won’t {verb} anything"
        " there yet.",
    )


def _note(flag: ExplainFlag) -> DecisionLine:
    what = flag.what.removesuffix(".")
    return line(
        theirs(what) if flag.rule in NAMES_ITS_BLOCKS else what,
        *(() if flag.block is None else (", in “", theirs(flag.block), "”")),
        f". {flag.why}",
    )


def _records(facts: DeployApprovalFacts) -> DecisionLine:
    """The number of records above which its Ask an Approver step asks on a run. Empty for a
    version with no such step."""
    note = () if facts.asks_note is None else (" ", theirs(facts.asks_note))
    if facts.asks_above is not None:
        above = counted(facts.asks_above, "record")
        return line(f"A run asks an Approver only above {above}.", *note)
    if facts.approvers is None:
        return []
    asks = counted(facts.approvers, "Approver")
    if facts.asks_on_each_run:
        return line(f"Every run asks {asks}, whatever the number.", *note)
    return line(f"A run that proposes a change asks {asks}, whatever the number.", *note)


def _who_decides(request: Request) -> Iterable[DecisionLine]:
    yield line(ONE_DECIDES if request.needs == 1 else TWO_DECIDE)
    yield line(WHO_CAN_DECIDE)
    yield approved_first(request)
