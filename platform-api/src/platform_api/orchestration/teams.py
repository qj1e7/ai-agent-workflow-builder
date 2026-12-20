"""The decision card as an Adaptive Card, and the two places it can go (ADR 0036, ADR 0075).

One function draws the card from the lines the app shows too, and writes no sentence of its own.
The practice copy stores it, and the Workflows webhook posts it to a real Teams channel, so both
show the same card. The card has one button, "Open in AI Workflow Builder", and the Approver
decides on our approval page under their own sign-in (ADR 0009).

Text we did not write, such as the agents' summary, the workflow's name and people's names, goes
only in a TextRun, which Teams shows as it is: a TextRun has no markdown. It also shows as plain
words (`words_only`): no markdown marks, and each web address left out with a note of the page
that shows it, so none can become a link. Our own headings go in a TextBlock. The card holds only
what the notice holds, so no token or key can reach a channel.
"""

import re
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from json import dumps
from typing import Annotated, Any, Final, Literal, cast
from zoneinfo import ZoneInfo

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer

from platform_api.db import Database, json
from platform_api.decision_card import (
    CardState,
    DecisionLine,
    DecisionRow,
    Request,
    RowAbout,
    Waiting,
    decision_card,
    line,
    own_work,
    theirs,
)
from platform_api.orchestration.dispatch import (
    PRACTICE,
    CardNotice,
    DispatchFailure,
    Identity,
    MessageRef,
    StopNotice,
)
from platform_api.orchestration.write_actions import one_line
from platform_api.shared import ApprovalId, RunId, new_id, shortened, shortened_apart
from platform_api.wire import WireModel

CARD_VERSION = "1.4"
"""Teams renders up to 1.6 for a bot, and the Workflows webhook is known to render 1.4. The card
uses nothing newer than 1.2."""
APP_NAME = "AI Workflow Builder"
OPEN_IN = f"Open in {APP_NAME}"
ASKS: Final = "Approval request"
STOPPED_KIND: Final = "Workflow stopped"
STOPPED: Final = "Stopped"
ALSO: Final = "Also on the request page:"
LABEL_WIDTH: Final = "96px"
"""The width of a fact's label, so every value in a panel starts at the same place."""
FALLBACK = "An approval request is waiting in AI Workflow Builder."
REMINDER_FALLBACK = "An approval request still waits for an answer in AI Workflow Builder."
SEE_ALL: Final = "Open the request to see them all."
CUT_SHORT: Final = "Part of this is cut short. Open the request to read it whole."
OUTCOME_FALLBACK = "An approval request was answered or ended. Open AI Workflow Builder to see it."
STOP_FALLBACK = "A workflow stopped. Open AI Workflow Builder to see why."
TEAMS_MESSAGE_LIMIT = 28 * 1024
"""Teams refuses a webhook message over 28 KB."""
LINES_SHOWN = 10
LINE_LIMIT = 300
SUMMARY_LIMIT = 300
CUTS: Final = ((LINES_SHOWN, 3 * LINE_LIMIT), (LINES_SHOWN, LINE_LIMIT), (5, 150), (3, 60))
"""How much of a card Teams gets: the most lines of one row, and the most characters of one line.
The first cut that fits under Teams' limit is the one sent."""

type Weight = Literal["default", "bolder"]
type Color = Literal["default", "good", "attention"]
type Spacing = Literal["none", "small", "medium"]
type Size = Literal["small", "large"]
type BoxStyle = Literal["emphasis", "good", "attention", "warning"]
type Page = Literal["request", "run"]
ADDRESS_ON: Final[dict[Page, str]] = {
    "request": "(address on the request page)",
    "run": "(address on the run page)",
}
"""What a card shows where text we did not write had a web address. The page its button opens
shows the address whole."""


class CardPart(WireModel):
    """A part of a card. A property left unset is left out, as Teams expects, wherever the card
    is written: to Teams, to the practice copy's API and to the contract fixtures."""

    # No return annotation: one would replace the part's JSON schema with a plain object.
    @model_serializer(mode="wrap")
    def _leave_out_unset(self, handler: SerializerFunctionWrapHandler):
        return {key: value for key, value in handler(self).items() if value is not None}


class TextRun(CardPart):
    """Text shown as it is. Teams applies no markdown to a TextRun."""

    type: Literal["TextRun"] = "TextRun"
    text: str
    weight: Weight | None = None
    color: Color | None = None
    size: Size | None = None
    isSubtle: bool | None = None
    italic: bool | None = None


class RichTextBlock(CardPart):
    type: Literal["RichTextBlock"] = "RichTextBlock"
    id: str | None = None
    """Only on a card the practice copy kept before ADR 0075."""
    spacing: Spacing | None = None
    inlines: list[TextRun]


class TextBlock(CardPart):
    """Our own fixed words only: Teams reads a TextBlock's text as markdown."""

    type: Literal["TextBlock"] = "TextBlock"
    id: str | None = None
    """Only on a card the practice copy kept before ADR 0075."""
    text: str
    wrap: bool = True
    weight: Weight | None = None
    size: Size | None = None
    isSubtle: bool | None = None
    spacing: Spacing | None = None
    separator: bool | None = None


type BoxItem = Annotated[RichTextBlock | TextBlock | ColumnSet, Field(discriminator="type")]
type ColumnItem = Annotated[RichTextBlock | TextBlock | Container, Field(discriminator="type")]


class Container(CardPart):
    """A box with a soft background and rounded corners: a card's panel of facts, or the label
    that says where it stands."""

    type: Literal["Container"] = "Container"
    style: BoxStyle = "emphasis"
    bleed: bool | None = None
    """Only on a card the practice copy kept before 20 Dec 2026, whose band spanned the card."""
    roundedCorners: bool | None = None
    spacing: Spacing | None = None
    items: list[BoxItem]


class Column(CardPart):
    type: Literal["Column"] = "Column"
    width: str
    """ "auto", "stretch", or a width in pixels such as LABEL_WIDTH."""
    verticalContentAlignment: Literal["center"] | None = None
    items: list[ColumnItem]


class ColumnSet(CardPart):
    """Parts side by side: a card's header, or a fact with its label on the left."""

    type: Literal["ColumnSet"] = "ColumnSet"
    spacing: Spacing | None = None
    columns: list[Column]


type CardElement = Annotated[
    RichTextBlock | TextBlock | Container | ColumnSet, Field(discriminator="type")
]


class OpenUrl(CardPart):
    type: Literal["Action.OpenUrl"] = "Action.OpenUrl"
    title: str
    url: str
    style: Literal["positive"] | None = None


class AdaptiveCard(CardPart):
    """The subset of the Adaptive Card schema our cards use, and the Portal draws."""

    type: Literal["AdaptiveCard"] = "AdaptiveCard"
    version: str = CARD_VERSION
    fallbackText: str = FALLBACK
    body: list[CardElement]
    actions: list[OpenUrl]

    def as_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def _runs(*runs: TextRun) -> RichTextBlock:
    return RichTextBlock(inlines=list(runs))


def header(kind: str, state: str, style: BoxStyle) -> ColumnSet:
    """A card's top line: the app and the kind of card on the left, and where it stands on the
    right, in a small label in the colour of that state."""
    named = Column(
        width="stretch",
        verticalContentAlignment="center",
        items=[
            TextBlock(text=APP_NAME, size="small", weight="bolder"),
            TextBlock(text=kind, size="small", isSubtle=True, spacing="none"),
        ],
    )
    label = Container(
        style=style,
        roundedCorners=True,
        items=[TextBlock(text=state, size="small", weight="bolder")],
    )
    return ColumnSet(
        columns=[
            named,
            Column(width="auto", verticalContentAlignment="center", items=[label]),
        ]
    )


def fact(label: str, said: list[RichTextBlock], *, first: bool = False) -> ColumnSet:
    """One fact in a panel: its label in a narrow column on the left, its lines on the right. The
    label is a TextRun, which shows no markdown, so it may be a name we did not write."""
    named = RichTextBlock(inlines=[TextRun(text=label, size="small", isSubtle=True)])
    return ColumnSet(
        spacing=None if first else "small",
        columns=[
            Column(width=LABEL_WIDTH, items=[named]),
            Column(width="stretch", items=list(said)),
        ],
    )


def panel(*facts: ColumnSet) -> Container:
    """A card's facts together, in a soft box with rounded corners."""
    return Container(roundedCorners=True, spacing="medium", items=list(facts))


def title(*runs: TextRun) -> RichTextBlock:
    return RichTextBlock(spacing="medium", inlines=list(runs))


def open_in(url: str) -> OpenUrl:
    """A card's one button, filled, as the one thing to do."""
    return OpenUrl(title=OPEN_IN, url=url, style="positive")


_IGNORABLE_MARKS = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u3164\uffa0")
"""Characters shown as nothing that are not format characters (Unicode category Cf)."""
_TOKEN = r"[^\s<>()\[\]]*"
_AFTER_SCHEME = re.compile(r"://(" + _TOKEN + ")")
_WWW_HOST = re.compile(r"(?i)(?<![/.])(www)\.(?=[^\W_])(" + _TOKEN + ")")


def _visible(text: str) -> str:
    """text without the characters shown as nothing: every format character (Cf), such as a
    zero-width space or a direction mark, plus a few others, and variation selectors."""
    return "".join(
        c
        for c in text
        if unicodedata.category(c) != "Cf"
        and c not in _IGNORABLE_MARKS
        and not ("\ufe00" <= c <= "\ufe0f" or "\U000e0100" <= c <= "\U000e01ef")
    )


def inert(text: str) -> str:
    """text with nothing a reader could follow (ADR 0036). Characters shown as nothing go first,
    so none can split a marker. Then:

    - every "://" becomes "[:]//", and the dots of the address after it are broken,
    - "www." that starts a host becomes "www[.]", with the host's dots broken. It starts a host
      unless a "/" or "." comes before it, as in a path or a longer name, and a letter or digit
      comes after it. A word character before it does not stop it, so "_www.evil.example" is
      broken too,
    - every "mailto:" loses its colon, and a markdown link loses its "](".

    Any case counts. Teams says every card text field takes basic markdown, and nothing says
    whether it links a bare address in a TextRun, so text we did not write never holds a link."""
    text = _visible(text)
    text = _AFTER_SCHEME.sub(lambda m: "://" + m.group(1).replace(".", "[.]"), text)
    text = text.replace("://", "[:]//")
    text = _WWW_HOST.sub(lambda m: m.group(1) + "[.]" + m.group(2).replace(".", "[.]"), text)
    text = re.sub(r"(?i)mailto:", lambda m: m.group(0)[:6] + "[:]", text)
    return text.replace("](", "] (")


_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
_LINK = re.compile(r"!?\[([^\[\]]*)\]\(([^()]*)\)")
_AUTOLINK = re.compile(r"(?i)<((?:[a-z][a-z0-9+.-]*:|www\.)[^<>\s]*|[^<>\s@]+@[^<>\s]+)>")
_TAG = re.compile(r"(?i)</?[a-z][a-z0-9-]*(?:\s[^<>]*)?/?>")
_ADDRESS = re.compile(
    r"(?i)[a-z0-9+.-]{0,20}://[^\s<>]*|(?<![/.])www\.(?=[^\W_])[^\s<>]*|mailto:[^\s<>]*"
)
_LINE_MARK = re.compile(r"(?m)^[ \t]*(?:#{1,6}(?=\s|$)|>+|[-*+](?=\s))")
_HEADING_MARK = re.compile(r"(?<!\S)#{1,6}(?=\s|$)")
_MARKS = re.compile(r"`+|\*{2,}|_{2,}|~{2,}")
_EMPHASIS = re.compile(r"(?<![^\s(\[{\"'])[*_](?=\S)|(?<=\S)[*_](?![^\s.,:;!?)\]}\"'])")
_AFTER_ADDRESS = ".,:;!?'\"*_~…"


def _left_out(found: re.Match[str], page: Page) -> str:
    """ADDRESS_ON in place of an address, with the marks after it that end a sentence or a
    bracket put back, as a reader would see them."""
    address = found[0]
    kept = address
    while kept:
        last = kept[-1]
        opened = {")": "(", "]": "["}.get(last)
        if last in _AFTER_ADDRESS or (opened and kept.count(opened) < kept.count(last)):
            kept = kept[:-1]
        else:
            break
    return ADDRESS_ON[page] + address[len(kept) :]


def words_only(text: str, page: Page) -> str:
    """Text we did not write as plain words on one line, for a Teams card (ADR 0036, amended 20 Dec
    2026). Characters shown as nothing go first, so none can split a marker. Then markdown's
    marks go: a tag but what it holds, bold, strike and code marks, a heading's "#", a quote's
    ">", a list's bullet, and a "*" or "_" around words. One inside a word stays, as in
    snake_case. A markdown link shows its words and its target.

    Each address goes last, so no mark removed after it can join one back together: anything
    "://", a "www." that starts a host (as `inert` reads one) or "mailto:" starts becomes
    ADDRESS_ON, until none is left."""
    words = _ESCAPED.sub(r"\1", _visible(text))
    words = _TAG.sub("", _AUTOLINK.sub(r"\1", words))
    words = _HEADING_MARK.sub("", _LINE_MARK.sub("", words))
    words = _EMPHASIS.sub("", _MARKS.sub("", words))
    words = _LINK.sub(lambda m: f"{m[1]} {m[2]}", words)
    while (left := _ADDRESS.sub(lambda m: _left_out(m, page), words)) != words:
        words = left
    said = " ".join(words.replace("](", "] (").split())
    # A space at either end joins it to the words we wrote beside it.
    return f"{' ' * text[:1].isspace()}{said}{' ' * text[-1:].isspace()}" if said else ""


def _plain(
    text: str,
    limit: int = LINE_LIMIT,
    weight: Weight | None = None,
    size: Size | None = None,
    *,
    page: Page,
) -> TextRun:
    """Text we did not write: plain words on one line, cut to length."""
    return TextRun(text=one_line(words_only(text, page), limit), weight=weight, size=size)


STATE_STYLES: Final[dict[CardState, BoxStyle]] = {
    "waiting": "warning",
    "approved": "good",
    "declined": "attention",
    "ended": "emphasis",
    "invalid": "attention",
}


def _drawn(
    said: DecisionLine,
    room: int,
    *,
    weight: Weight | None = None,
    spacing: Spacing | None = None,
    size: Size | None = None,
    quiet: bool = False,
    italic: bool = False,
) -> RichTextBlock:
    """One line of the decision card, cut to `room` characters. A piece we did not write shows as
    plain words, and is cut alone first, so a long one never hides the next."""
    style = TextRun(
        text="",
        weight=weight,
        size="small" if quiet else size,
        isSubtle=quiet or None,
        italic=italic or None,
    )
    runs: list[TextRun] = []
    for piece in said:
        if room < 1:
            if not runs[-1].text.endswith("…"):
                runs.append(style.model_copy(update={"text": "…"}))
            break
        if piece.ours:
            text = shortened(piece.text, room)
        else:
            text = shortened_apart(words_only(piece.text, "request"), LINE_LIMIT, room)
        runs.append(style.model_copy(update={"text": text}))
        room -= len(text)
    return RichTextBlock(spacing=spacing, inlines=runs)


SHOWN: Final[frozenset[RowAbout]] = frozenset(
    {"asked_by", "happens", "read", "risk", "not_checked"}
)
NAMED_ONLY: Final = frozenset({"When", "Systems"})
"""Of what happens, the rows a Teams card names instead of showing: when it runs, and each
system with its address, which a card leaves out anyway."""


def on_the_card(row: DecisionRow) -> bool:
    """Whether Teams shows the row: who asked, what it reads, changes and risks (ADR 0061, section
    3), and what a run couldn't check. The card names the others, which the request page shows
    (ADR 0075, amended 20 Dec 2026)."""
    return row.about in SHOWN and row.label not in NAMED_ONLY


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _row(row: DecisionRow, lines: int, room: int, *, first: bool) -> ColumnSet:
    more = len(row.lines) - lines
    said = [
        _drawn(one, room, spacing="none" if at else None)
        for at, one in enumerate(row.lines[:lines])
    ]
    if more > 0:
        said.append(_drawn(line(f"And {more} more. {SEE_ALL}"), room, spacing="none"))
    return fact(row.label, said, first=first)


def _card(notice: CardNotice, lines: int, room: int) -> AdaptiveCard:
    card = notice.card
    found = card.ai_summary
    again = [
        _drawn(one, room, weight=None if at else "bolder", spacing="none" if at else None)
        for at, one in enumerate(notice.reminder or notice.first)
    ]
    until = next((row for row in card.rows if row.about == "until"), None)
    head: list[CardElement] = [
        *again,
        header(ASKS, card.tag, STATE_STYLES[card.state]),
        _drawn(card.title, room, weight="bolder", size="large", spacing="medium"),
        *([_drawn(card.stands, room, spacing="small")] if card.stands else []),
        *(
            [_drawn(line(f"{until.label} ", *until.lines[0]), room, spacing="none", quiet=True)]
            if until is not None
            else []
        ),
    ]
    shown = [row for row in card.rows if on_the_card(row)]
    facts = [(row.about, _row(row, lines, room, first=at == 0)) for at, row in enumerate(shown)]
    tail: list[CardElement] = []
    if found is not None:
        tail += [
            TextBlock(text=found.label, size="small", isSubtle=True, spacing="medium"),
            _drawn([theirs(found.text)], room, spacing="none", italic=True),
        ]
    named = [row.label for row in card.rows if not on_the_card(row) and row is not until]
    if named:
        also = line(f"{ALSO} {_listed(named)}.")
        tail.append(_drawn(also, room, quiet=True, spacing="medium"))
    # What the run read says on its own row that the page shows each item in full.
    others = [part for about, part in facts if about != "read"]
    if any(map(_is_cut, [*head, *others, *tail])):
        tail.append(_drawn(line(CUT_SHORT), room, quiet=True))
    return AdaptiveCard(
        fallbackText=REMINDER_FALLBACK if notice.reminder else FALLBACK,
        body=[*head, *([panel(*(part for _, part in facts))] if facts else []), *tail],
        actions=[open_in(notice.open_url)],
    )


def _is_cut(part: CardElement | Column) -> bool:
    """Whether a line of it shows an ellipsis, which a cut text does. One typed with an ellipsis
    reads as cut too, which only sends the reader to the page."""
    match part:
        case Container(items=items) | Column(items=items):
            return any(_is_cut(item) for item in items)
        case ColumnSet(columns=columns):
            return any(_is_cut(column) for column in columns)
        case RichTextBlock(inlines=inlines):
            return any("…" in run.text for run in inlines)
        case TextBlock():
            return False


def decision_message(notice: CardNotice) -> AdaptiveCard:
    """The decision card as Teams shows it: the same lines in the same order. A long one is cut to
    stay under Teams' limit, and says so. The approval page shows them all."""
    for lines, room in CUTS[:-1]:
        if _fits(card := _card(notice, lines, room)):
            return card
    return _card(notice, *CUTS[-1])


def _fits(card: AdaptiveCard) -> bool:
    return len(dumps(webhook_message(card), ensure_ascii=False).encode()) < TEAMS_MESSAGE_LIMIT


def outcome_card(notice: CardNotice) -> AdaptiveCard:
    """A second card that says where the request stands now, for a channel that cannot edit the
    card it posted."""
    card = notice.card
    room = CUTS[0][1]
    return AdaptiveCard(
        fallbackText=OUTCOME_FALLBACK,
        body=[
            header(ASKS, card.tag, STATE_STYLES[card.state]),
            _drawn(card.title, room, weight="bolder", size="large", spacing="medium"),
            _drawn(card.stands or line(f"{card.tag}."), room, spacing="small"),
        ],
        actions=[open_in(notice.open_url)],
    )


def stop_card(notice: StopNotice) -> AdaptiveCard:
    """A live workflow stopped. It reports, and its one button opens the run in the app."""
    said = [
        (label, text)
        for label, text in (
            ("What happened", notice.what_happened),
            ("Effect", notice.what_affected),
            ("Next", notice.next_step),
        )
        if text
    ]
    facts = [
        fact(label, [_runs(_plain(text, page="run"))], first=at == 0)
        for at, (label, text) in enumerate(said)
    ]
    return AdaptiveCard(
        fallbackText=STOP_FALLBACK,
        body=[
            header(STOPPED_KIND, STOPPED, "attention"),
            title(_plain(notice.name, weight="bolder", size="large", page="run")),
            *([panel(*facts)] if facts else []),
        ],
        actions=[open_in(notice.open_url)],
    )


def webhook_message(card: AdaptiveCard) -> dict[str, Any]:
    """The body a Teams Workflows webhook takes: one message with the card as its attachment."""
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": card.as_json(),
            }
        ],
    }


_CHECKED_AT = datetime(2026, 12, 14, 2, 0, tzinfo=UTC)
_HOSTILE_NAME = "**Alice** [x](https://example.com)"
CHECK_NOTICE = CardNotice(
    approval_id=ApprovalId("apr_check"),
    link="/approvals/apr_check",
    open_url="https://example.com/approvals/apr_check",
    card=decision_card(
        line(theirs("**Card check** [open](https://example.com)"), ": approve 1 change"),
        [
            DecisionRow(about="asked_by", label="Asked by", lines=[own_work([_HOSTILE_NAME])]),
            DecisionRow(
                about="happens",
                label="Changes",
                lines=[
                    line(theirs(one))
                    for one in (
                        "Create Jira ticket in MOCK: **bold** [link](https://example.com) "
                        "www.example.com",
                        # words_only() leaves these. The check shows whether Teams links them.
                        "A bare name: example.com/approve, and a longer one: sub.example.com",
                        "A bare email: someone@example.com",
                        "A look-alike name: аррӏе.com, and with a scheme: https://аррӏе.com",
                    )
                ],
            ),
        ],
        Request(
            asks="run",
            asked_at=_CHECKED_AT,
            expires_at=_CHECKED_AT + timedelta(days=2),
            needs=1,
            answers=(),
            standing=Waiting(),
            zone=ZoneInfo("Asia/Singapore"),
        ),
        "**Approve now** [here](https://example.com) or https://example.com or www.example.com "
        "or mailto:someone@example.com. <at>Bob</at> _ok_ # Heading - item 1. item",
    ),
)
"""A card full of markup that must show as plain words, with no bold, no heading and no link but
the button. It also holds what words_only() leaves alone: a bare name, a longer name, a bare email
and a look-alike name in Cyrillic letters. infra/README.md says to post it to a test channel once,
before TEAMS_WEBHOOK_URL is set, and look at whether Teams links any of them."""


def check_card() -> AdaptiveCard:
    return decision_message(CHECK_NOTICE)


def practice_text(notice: CardNotice) -> str:
    """The card's lines in plain words, kept beside the card in the practice copy. The agents'
    words stay out, as no line here labels them as theirs."""
    lines = [
        *(notice.reminder or notice.first),
        notice.card.title,
        *(one for row in notice.card.rows for one in row.lines),
    ]
    return "\n".join("".join(piece.text for piece in one) for one in lines)


TELL_TEXT = "A run posted a notice. Open the run to see more."


@dataclass(frozen=True)
class TeamsMessage:
    id: str
    ts: datetime
    channel: str
    text: str
    link: str
    run_id: RunId | None
    """None for a set-up approval, which has no run."""
    approval_id: ApprovalId | None
    """None for a Tell notice and a stopped run, which ask for nothing, and for a reminder, as the
    message that asked is the one an Approver answers under."""
    card: AdaptiveCard | None
    """None only for a message posted before cards (migration 0009)."""


class TeamsStub:
    """The practice copy of Teams. It keeps the card a real channel gets, and edits it to show
    the outcome, as a bot will."""

    def __init__(
        self,
        db: Database,
        channel: str,
        *,
        shows_notices: bool | Callable[[], Awaitable[bool]] = False,
    ) -> None:
        self._db = db
        self._channel = channel
        self._shows_notices = shows_notices
        """Whether the Tell notices the practice Tell copy kept show here, as they do while this
        copy is where approval cards go too. Read when the messages are, since Settings decides
        it (ADR 0063)."""

    @property
    def name(self) -> str:
        return self._channel

    @property
    def identity(self) -> Identity:
        return PRACTICE

    async def name_now(self) -> str:
        return self._channel

    async def identity_now(self) -> Identity:
        return PRACTICE

    async def announce(self, notice: CardNotice) -> MessageRef:
        """One message per request. A request that now asks one more Approver shows so on it. A
        reminder is a new message, and the one that asked stays as it is."""
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    "INSERT INTO orchestration.teams_stub_messages "
                    "(id, ts, channel, text, link, run_id, approval_id, card) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (approval_id) DO UPDATE"
                    " SET card = EXCLUDED.card, text = EXCLUDED.text RETURNING id, channel",
                    (
                        new_id("tm"),
                        uow.now,
                        self._channel,
                        practice_text(notice),
                        notice.link,
                        notice.run_id,
                        None if notice.reminder else notice.approval_id,
                        json(decision_message(notice).as_json()),
                    ),
                )
            ).fetchone()
        assert row is not None
        return MessageRef(channel=row["channel"], id=row["id"], identity=self.identity)

    async def post_stop(self, notice: StopNotice) -> None:
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.teams_stub_messages "
                "(id, ts, channel, text, link, run_id, card) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    new_id("tm"),
                    uow.now,
                    self._channel,
                    STOP_FALLBACK,
                    notice.link,
                    notice.run_id,
                    json(stop_card(notice).as_json()),
                ),
            )

    async def update(self, ref: MessageRef, notice: CardNotice) -> None:
        """The card as it is now, in the place of the one that asked."""
        async with self._db.transaction("orchestration") as uow:
            done = await uow.conn.execute(
                "UPDATE orchestration.teams_stub_messages SET card = %s WHERE id = %s",
                (json(decision_message(notice).as_json()), ref.id),
            )
        if done.rowcount != 1:
            raise DispatchFailure(f"the practice Teams copy has no message {ref.id}")

    async def messages(self) -> list[TeamsMessage]:
        """The cards and the Tell notices the practice copy kept, in time order."""
        async with self._db.transaction("orchestration") as uow:
            rows = await (
                await uow.conn.execute(
                    "SELECT id, ts, channel, text, link, run_id, approval_id, card "
                    "FROM orchestration.teams_stub_messages"
                )
            ).fetchall()
            told = (
                await (
                    await uow.conn.execute(
                        "SELECT id, ts, run_id, body FROM orchestration.tell_practice_messages"
                    )
                ).fetchall()
                if (
                    self._shows_notices
                    if isinstance(self._shows_notices, bool)
                    else await self._shows_notices()
                )
                else []
            )
        messages = [
            TeamsMessage(
                id=row["id"],
                ts=row["ts"],
                channel=row["channel"],
                text=row["text"],
                link=row["link"],
                run_id=None if row["run_id"] is None else RunId(row["run_id"]),
                approval_id=None if row["approval_id"] is None else ApprovalId(row["approval_id"]),
                card=None if row["card"] is None else AdaptiveCard.model_validate(row["card"]),
            )
            for row in rows
        ]
        for row in told:
            attachments = cast("list[dict[str, Any]]", row["body"].get("attachments") or [])
            if not attachments:  # An email-only notice has no card to show.
                continue
            messages.append(
                TeamsMessage(
                    id=row["id"],
                    ts=row["ts"],
                    channel=self._channel,
                    text=TELL_TEXT,
                    link=f"/runs/{row['run_id']}",
                    run_id=RunId(row["run_id"]),
                    approval_id=None,
                    card=AdaptiveCard.model_validate(attachments[0]["content"]),
                )
            )
        return sorted(messages, key=lambda m: (m.ts, m.id))
