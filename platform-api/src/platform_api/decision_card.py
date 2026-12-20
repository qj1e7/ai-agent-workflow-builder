"""The decision card: what an approval request says to the person who decides (ADR 0075).

The builder fills a deploy's rows and the orchestration context fills a run's. The shape, the
order of the rows and every sentence the two share are here, so no place that draws a card writes
a sentence of its own. Pure: it asks no model and reads no clock."""

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal, Self, get_args
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from platform_api.shared import ASK_WHO_RUNS_IT, sentence, shortened, shortened_apart
from platform_api.wire import WireModel


class DecisionPiece(WireModel):
    text: str
    ours: bool = Field(
        description="True only when code wrote every word. False for a name, a ticket, a model's "
        "words or a sentence that holds one: draw it as plain text, never as markup or a link."
    )
    full: str | None = Field(
        default=None,
        exclude_if=lambda full: full is None,
        description="The whole text, only when `text` was cut short, and cleaned the same way. The "
        "approval page must show it. It is as much not ours as `text` is.",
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

type CardState = Literal["waiting", "approved", "declined", "ended", "invalid"]
"""`invalid` is a request whose recorded answers can't count, so nobody can approve it."""
TAGS: Final[dict[CardState, str]] = {
    "waiting": "Waiting for approval",
    "approved": "Approved",
    "declined": "Declined",
    "ended": "Ended",
    "invalid": "Can’t be approved",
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
        description="What to say to someone who answers from a page left open after it stopped "
        "waiting. Null while it waits."
    )

    @model_validator(mode="after")
    def _rows_in_order(self) -> Self:
        places = [ROW_ORDER.index(row.about) for row in self.rows]
        if places != sorted(places):
            raise ValueError("The rows of a decision card keep the order in ADR 0075.")
        return self


THEIRS_LIMIT: Final = 300
"""The most characters of one piece we didn't write, as on today's Teams cards."""
UNSEEN: Final = "\ufffd"
"""Stands where characters a reader can't see were taken out."""
_DRAWN_AS_NOTHING: Final = frozenset(
    "\u034f\u115f\u1160\u17b4\u17b5\u180b\u180c\u180d\u180f\u2800\u3164\uffa0"
)


def theirs(text: str) -> DecisionPiece:
    """Text code didn't write, or a sentence that holds some, as one short line. White space is
    one space, as a screen draws it. Characters that draw as nothing or turn the line around show
    as `UNSEEN`, and a long text ends in an ellipsis, so neither reads as another name. Any other
    look-alike letter stays as it was typed. A text cut short keeps the host of an address whole
    (`shortened`) and carries all of it in `full`, for the approval page to show below the card.

    Markdown stays as it was typed, because a card gives it no meaning. So the app must draw a
    piece as a text node, never as HTML or markdown. Teams reads basic markdown in its text
    fields, so there a piece that isn't ours may go only in a `TextRun`, as plain words with no
    address (`words_only`, ADR 0036)."""
    whole = _cleaned(text)
    return _cut_from(whole, shortened(whole, THEIRS_LIMIT))


def a_change(text: str) -> DecisionPiece:
    """A line code wrote around a workflow's own names and values: `theirs`, with each address cut
    on its own, so neither a long name nor the old address can push the new one off the card."""
    whole = _cleaned(text)
    return _cut_from(whole, shortened_apart(whole, THEIRS_LIMIT))


def _cut_from(whole: str, shown: str) -> DecisionPiece:
    return DecisionPiece(text=shown, ours=False, full=None if shown == whole else whole)


def _cleaned(text: str) -> str:
    said: list[str] = []
    for c in " ".join(text.split()):
        if not _unseen(c):
            said.append(c)
        elif c == "\ufe0f" and said and unicodedata.category(said[-1]) == "So":
            continue  # It only asks for the colour drawing of the same symbol.
        elif said[-1:] != [UNSEEN]:
            said.append(UNSEEN)
    return "".join(said) or (UNSEEN if text else "")


def _unseen(c: str) -> bool:
    """A control, a direction mark, a zero-width character, or another that draws as nothing."""
    return (
        unicodedata.category(c).startswith("C")
        or c in _DRAWN_AS_NOTHING
        or "\ufe00" <= c <= "\ufe0f"
        or "\U000e0100" <= c <= "\U000e01ef"
    )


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
            said[-1] = _joined(said[-1], piece)
        else:
            said.append(piece)
    return said


def _joined(one: DecisionPiece, other: DecisionPiece) -> DecisionPiece:
    cut = one.full is not None or other.full is not None
    full = (one.full or one.text) + (other.full or other.text) if cut else None
    return DecisionPiece(text=one.text + other.text, ours=one.ours, full=full)


def each(names: Sequence[str], last: Literal["and", "or"] = "and") -> DecisionLine:
    """Names as English lists them, each a piece of its own, so a long one is cut alone and never
    hides the next."""
    said: list[str | DecisionPiece] = []
    for at, name in enumerate(names):
        if at:
            said.append(f" {last} " if at == len(names) - 1 else ", ")
        said.append(theirs(name))
    return line(*said)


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


@dataclass(frozen=True)
class CantCount:
    why: str
    """Why its recorded answers can't count."""


type Standing = Waiting | SaidYes | SaidNo | EndedUnanswered | CantCount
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
    others = each(names)[1:]
    return line(opening(names[0]), *others, " can’t decide, because it is their own work.")


def approved_first(request: Request) -> DecisionLine:
    """Who approved a request that needs two, and when. Empty before the first yes, and for a
    request whose answers can't count."""
    if request.needs < 2 or not request.answers or not request.answers[0].approves:
        return []
    if isinstance(request.standing, CantCount):
        return []
    first = request.answers[0]
    return line(opening(first.by), f" approved it first, {request.when(first.at)}.")


def decision_card(
    title: DecisionLine, rows: Iterable[DecisionRow], request: Request, found: str = ""
) -> DecisionCard:
    """The card, with what every request says alike: until when, and where it stands. A
    decided card keeps no deadline, since nothing waits for it."""
    state = _state(request.standing)
    until: DecisionLine = []
    if request.expires_at is not None and state not in ("approved", "declined"):
        then = f" {UNANSWERED[request.asks]}" if state == "waiting" else ""
        until = line(f"{moment(request.expires_at, request.zone)}.{then}")
    return DecisionCard(
        title=title,
        state=state,
        tag=TAGS[state],
        rows=[*rows, *row("until", "Until", [until])],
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
        case CantCount():
            return "invalid"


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
        case CantCount(why):
            return _cant_be_approved(why)


def _cant_be_approved(why: str) -> DecisionLine:
    return line(f"It can’t be approved. {why} {ASK_WHO_RUNS_IT}")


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
        case CantCount(why):
            return line(*_cant_be_approved(why), f" {PRESS_CHANGED_NOTHING}")
