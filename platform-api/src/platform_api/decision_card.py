"""The decision card: what an approval request says to the person who decides (ADR 0075).

The builder fills a deploy's rows and the orchestration context fills a run's. The shape, the
order of the rows and every sentence the two share are here, so no place that draws a card writes
a sentence of its own. Pure: it asks no model and reads no clock."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal, Self, get_args
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from platform_api.shared import listed, sentence
from platform_api.wire import WireModel


class DecisionPiece(WireModel):
    text: str
    ours: bool = Field(
        description="True only when code wrote every word. False for a name, a ticket, a model's "
        "words or a sentence that holds one: draw it as plain text, never as markup or a link."
    )


type DecisionLine = list[DecisionPiece]
"""One line, in pieces. Read its text by joining them."""

type RowAbout = Literal[
    "asked_by",
    "happens",
    "read",
    "changed",
    "risk",
    "records",
    "not_checked",
    "who_decides",
    "until",
]
"""What a row is about, in the order every card says them (ADR 0075, section 1)."""
ROW_ORDER: Final[tuple[RowAbout, ...]] = get_args(RowAbout.__value__)

type CardState = Literal["waiting", "approved", "declined", "ended"]
TAGS: Final[dict[CardState, str]] = {
    "waiting": "Waiting for approval",
    "approved": "Approved",
    "declined": "Declined",
    "ended": "Ended",
}
AI_SUMMARY: Final = "AI summary, to help you read"


class DecisionRow(WireModel):
    about: RowAbout
    label: str
    lines: list[DecisionLine] = Field(min_length=1)


class AiSummary(WireModel):
    """What the agents wrote. Help for the reader and never the check: nothing is said only
    here, no rule reads it and the digest never covers it (ADR 0075, section 2)."""

    label: Literal["AI summary, to help you read"] = AI_SUMMARY
    text: str


class DecisionCard(WireModel):
    """What an approval request says, in finished lines. Draw the title, the rows in this order,
    the AI summary in its own box, then where it stands. The card holds no button and nothing to
    decide with: who may decide is the gate's answer, beside it."""

    title: DecisionLine
    state: CardState
    tag: str = Field(description="Its state in words, for the card's tag.")
    rows: list[DecisionRow] = Field(
        description="Always in this order. A row with nothing to say is left out."
    )
    ai_summary: AiSummary | None
    stands: DecisionLine = Field(
        description="Where it stands: who answered, when, and what happened since. Empty while "
        "it waits for its first answer, when the tag says it."
    )
    late_press: DecisionLine | None = Field(
        description="What to say to someone who answers from a page left open after it was "
        "decided or ended. Null while it waits."
    )

    @model_validator(mode="after")
    def _rows_in_order(self) -> Self:
        places = [ROW_ORDER.index(row.about) for row in self.rows]
        if places != sorted(places):
            raise ValueError("The rows of a decision card keep the ADR's order.")
        return self


def theirs(text: str) -> DecisionPiece:
    """Text code didn't write, or a sentence that holds some."""
    return DecisionPiece(text=text, ours=False)


def opening(name: str) -> DecisionPiece:
    """A name that starts a sentence: someone off the People list is named in words."""
    return theirs(name[:1].upper() + name[1:])


def line(*parts: str | DecisionPiece) -> DecisionLine:
    """A line from its parts: a plain string is our own words. Parts that follow each other and
    are whose words the last one's were become one piece."""
    said: DecisionLine = []
    for part in parts:
        piece = DecisionPiece(text=part, ours=True) if isinstance(part, str) else part
        if not piece.text:
            continue
        if said and said[-1].ours == piece.ours:
            said[-1] = DecisionPiece(text=said[-1].text + piece.text, ours=piece.ours)
        else:
            said.append(piece)
    return said


def row(about: RowAbout, label: str, lines: Iterable[DecisionLine]) -> list[DecisionRow]:
    """The row, or none when it has nothing to say."""
    said = [one for one in lines if one]
    return [DecisionRow(about=about, label=label, lines=said)] if said else []


def counted(number: int, one: str) -> str:
    return f"{number} {one}" if number == 1 else f"{number} {one}s"


def moment(at: datetime, zone: ZoneInfo) -> str:
    """A day and a time in the team's zone: "Monday 14 Dec at 10:00"."""
    here = at.astimezone(zone)
    return f"{here:%A} {here.day} {here:%b} at {here:%H:%M}"


@dataclass(frozen=True)
class GateAnswer:
    """One decision the gate recorded, with its person by name."""

    by: str
    approves: bool
    at: datetime
    reason: str | None = None


@dataclass(frozen=True)
class Waiting:
    pass


@dataclass(frozen=True)
class SaidYes:
    since: DecisionLine
    """What became of the deploy or the run since, in its own page's words."""


@dataclass(frozen=True)
class SaidNo:
    pass


@dataclass(frozen=True)
class EndedUnanswered:
    how: DecisionLine
    """How it ended, then that nothing happened."""


type Standing = Waiting | SaidYes | SaidNo | EndedUnanswered
"""How the gate's rules read the request, never worked out again here."""

type Asks = Literal["deploy", "run"]
NOTHING_HAPPENED: Final[dict[Asks, str]] = {
    "deploy": "Nothing went live.",
    "run": "Nothing was written.",
}
UNANSWERED: Final[dict[Asks, str]] = {
    "deploy": "If nobody answers by then, nothing goes live.",
    "run": "If nobody answers by then, nothing is written.",
}
NOBODY_ANSWERED: Final = "Nobody answered in time."
PRESS_CHANGED_NOTHING: Final = "Your press changed nothing."


@dataclass(frozen=True)
class Request:
    """What a deploy's request and a run's have alike: when it was asked, when it ends, how many
    Approvers it needs, who answered and how it stands."""

    asks: Asks
    asked_at: datetime
    expires_at: datetime | None
    needs: int
    answers: Sequence[GateAnswer]
    standing: Standing
    zone: ZoneInfo

    def when(self, at: datetime) -> str:
        """When it was answered. The day is left out on the day it was asked, which the card
        already names."""
        here, asked = at.astimezone(self.zone), self.asked_at.astimezone(self.zone)
        return f"at {here:%H:%M}" if here.date() == asked.date() else f"on {moment(at, self.zone)}"


def own_work(names: Sequence[str]) -> DecisionLine:
    """Who can't decide it. `names` are the request's parties, each once."""
    if not names:
        return []
    return line(opening(listed(names)), " can’t decide, because it is their own work.")


def approved_first(request: Request) -> DecisionLine:
    """Who approved a request that needs two, and when. Empty before the first yes."""
    if request.needs < 2 or not request.answers or not request.answers[0].approves:
        return []
    first = request.answers[0]
    return line(opening(first.by), f" approved it first, {request.when(first.at)}.")


def decision_card(
    title: DecisionLine, rows: Iterable[DecisionRow], request: Request, found: str = ""
) -> DecisionCard:
    """The card, with what every request says alike: until when, and where it stands."""
    until = (
        []
        if request.expires_at is None
        else [line(f"{moment(request.expires_at, request.zone)}. {UNANSWERED[request.asks]}")]
    )
    state = _state(request.standing)
    return DecisionCard(
        title=title,
        state=state,
        tag=TAGS[state],
        rows=[*rows, *row("until", "Until", until)],
        ai_summary=AiSummary(text=found) if found.strip() else None,
        stands=_stands(request),
        late_press=_late_press(request),
    )


def _state(standing: Standing) -> CardState:
    match standing:
        case Waiting():
            return "waiting"
        case SaidYes():
            return "approved"
        case SaidNo():
            return "declined"
        case EndedUnanswered():
            return "ended"


def _by(request: Request, answer: GateAnswer, before: str) -> DecisionLine:
    """Who gave an answer and when, after `before`: "Approved by Bob at 10:12"."""
    return line(f"{before} by ", theirs(answer.by), f" {request.when(answer.at)}")


def _stands(request: Request) -> DecisionLine:
    match request.standing:
        case Waiting():
            first = approved_first(request)
            return line(*first, " It needs a second Approver.") if first else []
        case SaidYes(since):
            first, *rest = request.answers
            then = [piece for a in rest for piece in _by(request, a, ", then")]
            return line(*_by(request, first, "Approved"), *then, ". " if since else ".", *since)
        case SaidNo():
            *before, last = request.answers
            yes = [piece for a in before for piece in _by(request, a, "Approved")]
            declined = _by(request, last, ", then declined" if before else "Declined")
            why = line(": ", theirs(sentence(last.reason))) if last.reason else line(".")
            return line(*yes, *declined, *why, f" {NOTHING_HAPPENED[request.asks]}")
        case EndedUnanswered(how):
            first = approved_first(request)
            return line(*first, " " if first else "", *how)


def _late_press(request: Request) -> DecisionLine | None:
    match request.standing:
        case Waiting():
            return None
        case SaidYes() | SaidNo():
            last = request.answers[-1]
            did = "approved" if last.approves else "declined"
            when = request.when(last.at)
            return line(opening(last.by), f" {did} this {when}. {PRESS_CHANGED_NOTHING}")
        case EndedUnanswered(how):
            return line(*how, f" {PRESS_CHANGED_NOTHING}")
