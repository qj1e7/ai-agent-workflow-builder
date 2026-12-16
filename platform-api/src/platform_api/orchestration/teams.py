"""The approval request as an Adaptive Card, and the two places it can go (ADR 0036).

One function builds the card. The practice copy stores it, and the Workflows webhook posts it to a
real Teams channel, so both show the same card. The card has one button, "Open in AI Workflow
Builder", and the Approver decides on our approval page under their own sign-in (ADR 0009).

Text we did not write, such as the agents' summary, the workflow's name and people's names, goes
only in a TextRun, which Teams shows as it is: a TextRun has no markdown. Its web addresses and
markdown links are also broken, so none can become a link. Our own fixed words go in a
TextBlock. The card holds only what the notice holds, so no token or key can reach a channel.
"""

import re
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Annotated, Any, Final, Literal, cast

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer

from platform_api.db import Database, json
from platform_api.orchestration.dispatch import (
    PRACTICE,
    ApprovalNotice,
    ApprovalOutcome,
    AskedStep,
    DispatchFailure,
    Identity,
    MessageRef,
    SetUpNotice,
    StopNotice,
)
from platform_api.orchestration.runs import sentence
from platform_api.orchestration.write_actions import listed, one_line
from platform_api.shared import ApprovalId, RunId, new_id
from platform_api.wire import WireModel

CARD_VERSION = "1.4"
"""Teams renders up to 1.6 for a bot, and the Workflows webhook is known to render 1.4. The card
uses nothing newer than 1.2."""
OPEN_IN = "Open in AI Workflow Builder"
FALLBACK = "An approval request is waiting in AI Workflow Builder."
STOP_FALLBACK = "A workflow stopped. Open AI Workflow Builder to see why."
TEAMS_MESSAGE_LIMIT = 28 * 1024
"""Teams refuses a webhook message over 28 KB."""
LINES_SHOWN = 10
LINE_LIMIT = 300
SUMMARY_LIMIT = 300
OUTCOME_ID = "outcome"
OUTCOME_NOTE_ID = "outcome_note"
ASKING_ID = "ask"
"""The start of the id of each part of a card that asks for a decision. A decided card drops
them and keeps what was asked (walk 11, minor 10)."""

type Weight = Literal["default", "bolder"]
type Color = Literal["default", "good", "attention"]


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


class RichTextBlock(CardPart):
    type: Literal["RichTextBlock"] = "RichTextBlock"
    id: str | None = None
    inlines: list[TextRun]


class TextBlock(CardPart):
    """Our own fixed words only: Teams reads a TextBlock's text as markdown."""

    type: Literal["TextBlock"] = "TextBlock"
    id: str | None = None
    text: str
    wrap: bool = True
    weight: Weight | None = None


type CardElement = Annotated[RichTextBlock | TextBlock, Field(discriminator="type")]


class OpenUrl(CardPart):
    type: Literal["Action.OpenUrl"] = "Action.OpenUrl"
    title: str
    url: str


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


def _asking(part: str, elements: list[CardElement]) -> list[CardElement]:
    """The elements of one part that asks for a decision, each with an id of its own."""
    return [e.model_copy(update={"id": f"{ASKING_ID}_{part}_{n}"}) for n, e in enumerate(elements)]


def _asks(element: CardElement) -> bool:
    return element.id is not None and element.id.startswith(f"{ASKING_ID}_")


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
    text = _AFTER_SCHEME.sub(lambda m: "[:]//" + m.group(1).replace(".", "[.]"), text)
    text = _WWW_HOST.sub(lambda m: m.group(1) + "[.]" + m.group(2).replace(".", "[.]"), text)
    text = re.sub(r"(?i)mailto:", lambda m: m.group(0)[:6] + "[:]", text)
    return text.replace("](", "] (")


def _plain(
    text: str, limit: int = LINE_LIMIT, weight: Weight | None = None, color: Color | None = None
) -> TextRun:
    """Text we did not write: on one line, cut to length, and with no working link."""
    return TextRun(text=one_line(inert(text), limit), weight=weight, color=color)


def _either(names: tuple[str, ...]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " or " + names[-1]


def _who(step: AskedStep) -> str:
    return _either(step.who) if step.who else "Any Approver"


def _changes(count: int) -> str:
    return "1 change" if count == 1 else f"{count} changes"


def _first_upper(text: str) -> str:
    return text[:1].upper() + text[1:]


def _listed_lines(lines: tuple[str, ...], total: int | None = None) -> list[CardElement]:
    shown: list[CardElement] = [_runs(_plain(f"• {line}")) for line in lines[:LINES_SHOWN]]
    more = (len(lines) if total is None else total) - min(len(lines), LINES_SHOWN)
    if more > 0:
        shown.append(_runs(TextRun(text=f"And {more} more. Open the request to see them all.")))
    return shown


def _what(notice: ApprovalNotice) -> list[CardElement]:
    lines = notice.lines or tuple(_first_upper(a) for a in notice.actions)
    owner: list[CardElement] = (
        [_runs(TextRun(text="Set up by "), _plain(notice.owner_name))] if notice.owner_name else []
    )
    wants = f" wants to make {_changes(len(lines))}." if lines else " wants to carry on."
    waits = (
        "Nothing is written until an Approver approves it." if lines else "Waiting for an Approver."
    )
    return [
        _runs(_plain(notice.use_case_name, weight="bolder"), TextRun(text=wants)),
        *_asking("wait", [_runs(TextRun(text=waits))]),
        *([_runs(_plain(notice.counted))] if notice.counted else []),
        *owner,
        *_listed_lines(lines),
    ]


def _next_steps(notice: ApprovalNotice) -> list[CardElement]:
    """The steps an Ask an Approver step guards (DG-ASK). Their names are the maker's words."""
    if not notice.guards:
        return []
    return [TextBlock(text="Next steps", weight="bolder"), *_listed_lines(notice.guards)]


def _read(notice: ApprovalNotice) -> list[CardElement]:
    """The first few items the run brought to the step, each cut to a line. They are the run's
    data. The Approver decides on the approval page, which shows every item in full."""
    if not notice.read_count:
        return []
    count = "1 item" if notice.read_count == 1 else f"{notice.read_count} items"
    return _asking(
        "read",
        [
            TextBlock(text="What the run read", weight="bolder"),
            _runs(TextRun(text=f"{count}. Approving passes them on to the next steps.")),
            *(_runs(_plain(f"• {line}")) for line in notice.read),
            _runs(TextRun(text=SEE_ALL)),
        ],
    )


SEE_ALL: Final = "See all on the approval page, in full, before you decide."


def _found(notice: ApprovalNotice) -> list[CardElement]:
    said = one_line(notice.summary, SUMMARY_LIMIT)
    if not said:
        return []
    return [
        TextBlock(text="What the agents found", weight="bolder"),
        _runs(_plain(notice.summary, SUMMARY_LIMIT)),
    ]


def _deciders(notice: ApprovalNotice) -> list[CardElement]:
    steps = notice.steps
    if not steps:
        return [
            TextBlock(text="Who can decide", weight="bolder"),
            _runs(TextRun(text="Any Approver who is not part of this run")),
        ]
    if len(steps) == 1:
        who: list[CardElement] = [
            TextBlock(text="Who can decide", weight="bolder"),
            _runs(_plain(_who(steps[0]))),
        ]
    else:
        who = [
            TextBlock(text="Who can decide, one after the other", weight="bolder"),
            *(_runs(_plain(f"{n}. {s.label}: {_who(s)}")) for n, s in enumerate(steps, 1)),
        ]
    if notice.not_deciding:
        who.append(
            _runs(
                _plain(
                    _first_upper(
                        f"{listed(notice.not_deciding)} can’t decide, "
                        "because this run is their own work."
                    )
                )
            )
        )
    return who


def approval_card(notice: ApprovalNotice) -> AdaptiveCard:
    return AdaptiveCard(
        body=[
            *_what(notice),
            *_next_steps(notice),
            *_read(notice),
            *_found(notice),
            *_asking("who", _deciders(notice)),
        ],
        actions=[OpenUrl(title=OPEN_IN, url=notice.open_url)],
    )


def _decided(outcome: ApprovalOutcome) -> str:
    if outcome.verdict == "approved":
        return f"Approved by {listed(outcome.by)}"
    if outcome.approved_first and outcome.verdict != "declined":
        # The first of two Approvers said yes, and it ended before the second one did.
        ended = _decided(replace(outcome, approved_first=()))
        ended = ended.removesuffix(" before an answer").replace("Nobody", "Nobody else")
        first = ", then ".join(outcome.approved_first)
        return f"Approved by {first}, then {ended[0].lower()}{ended[1:]}"
    if outcome.verdict == "cancelled":
        return "Deleted before an answer"
    if outcome.verdict == "closed":
        return "Closed by an update before an answer"
    if outcome.verdict == "replaced":
        return "Changed before an answer"
    if outcome.verdict == "expired":
        return "Nobody answered in time"
    if outcome.verdict == "withdrawn":
        return "Withdrawn before an answer"
    if outcome.verdict == "ended":
        return "Cancelled before an answer"
    by = listed(outcome.by)
    if outcome.approved_first:
        return f"Approved by {', then '.join(outcome.approved_first)}, then declined by {by}"
    return f"Declined by {by}"


def _declined_note(outcome: ApprovalOutcome) -> str:
    """What the declined record says after who decided, the same words the Portal shows."""
    reason = f" Reason: {sentence(outcome.reason)}" if outcome.reason else ""
    return f"{outcome.nothing}{reason}"


def _outcome_blocks(outcome: ApprovalOutcome) -> list[CardElement]:
    color: Color = "good" if outcome.verdict == "approved" else "attention"
    decided = RichTextBlock(
        id=OUTCOME_ID,
        inlines=[_plain(_decided(outcome), weight="bolder", color=color)],
    )
    if outcome.verdict == "approved":
        if outcome.after is None:
            return [decided]
        return [decided, RichTextBlock(id=OUTCOME_NOTE_ID, inlines=[_plain(outcome.after)])]
    return [decided, RichTextBlock(id=OUTCOME_NOTE_ID, inlines=[_plain(_declined_note(outcome))])]


WHO_CAN_DECIDE: Final = "Any Approver who is not part of this workflow"
ONE_DECIDES: Final = "Nothing goes live until an Approver approves it."
TWO_DECIDE: Final = (
    "It deletes something or changes who has access, so two different Approvers decide, one after"
    " the other. Nothing goes live until both approve it."
)


def _who_decides(notice: SetUpNotice) -> str:
    if notice.approvers == 1:
        return ONE_DECIDES
    if not notice.approved_first:
        return TWO_DECIDE
    return f"{listed(notice.approved_first)} approved it. {TWO_DECIDE}"


def deploy_card(notice: SetUpNotice) -> AdaptiveCard:
    """A deploy approval: how many Approvers decide, code's own In short, then who can. Nothing
    goes live until they approve it on the page the button opens."""
    not_deciding: list[CardElement] = (
        [
            _runs(
                _plain(
                    _first_upper(
                        f"{listed(notice.not_deciding)} can’t decide, because it is their own work."
                    )
                )
            )
        ]
        if notice.not_deciding
        else []
    )
    return AdaptiveCard(
        body=[
            _runs(
                TextRun(text="Deploy to live: "),
                _plain(notice.name, weight="bolder"),
                TextRun(text=", from "),
                _plain(notice.sent_by, weight="bolder"),
                TextRun(text="."),
            ),
            *_asking("wait", [_runs(_plain(_who_decides(notice)))]),
            _runs(_plain(notice.in_short, SUMMARY_LIMIT)),
            *_asking(
                "who",
                [
                    TextBlock(text="Who can decide", weight="bolder"),
                    _runs(TextRun(text=WHO_CAN_DECIDE)),
                    *not_deciding,
                ],
            ),
        ],
        actions=[OpenUrl(title=OPEN_IN, url=notice.open_url)],
    )


def practice_deploy_text(notice: SetUpNotice) -> str:
    return (
        f"Deploy to live: {notice.name}, from {notice.sent_by}. "
        f"Open the approval page to decide. {_who_decides(notice)}"
    )


def stop_card(notice: StopNotice) -> AdaptiveCard:
    """A live workflow stopped. It reports, and its one button opens the run in the app."""
    lines = (notice.what_happened, notice.what_affected, notice.next_step)
    said = [run for line in lines if line for run in (_plain(line), TextRun(text=" "))]
    return AdaptiveCard(
        fallbackText=STOP_FALLBACK,
        body=[
            _runs(_plain(notice.name, weight="bolder"), TextRun(text=" stopped", weight="bolder")),
            _runs(*said[:-1]),
        ],
        actions=[OpenUrl(title=OPEN_IN, url=notice.open_url)],
    )


def with_outcome(card: AdaptiveCard, outcome: ApprovalOutcome) -> AdaptiveCard:
    """The card as a bot would edit it once the request is decided: the outcome on top, then
    what was asked, with no part that asks for a decision."""
    rest = [e for e in card.body if e.id not in (OUTCOME_ID, OUTCOME_NOTE_ID) and not _asks(e)]
    return card.model_copy(update={"body": [*_outcome_blocks(outcome), *rest]})


def outcome_card(outcome: ApprovalOutcome) -> AdaptiveCard:
    """A second card with the outcome, for a channel that cannot edit the card it posted."""
    after = (
        ("." if outcome.after is None else f". {outcome.after}")
        if outcome.verdict == "approved"
        else f". {_declined_note(outcome)}"
    )
    decided = _decided(outcome)
    return AdaptiveCard(
        body=[
            _runs(
                _plain(outcome.use_case_name, weight="bolder"),
                _plain(f": {decided[0].lower()}{decided[1:]}{after}"),
            )
        ],
        actions=[OpenUrl(title=OPEN_IN, url=outcome.open_url)],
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


CHECK_NOTICE = ApprovalNotice(
    run_id=RunId("run_check"),
    approval_id=ApprovalId("apr_check"),
    use_case_name="**Card check** [open](https://example.com)",
    actions=("create a Jira ticket",),
    link="/approvals/apr_check",
    open_url="https://example.com/approvals/apr_check",
    summary=(
        "**Approve now** [here](https://example.com) or https://example.com or www.example.com "
        "or mailto:someone@example.com. <at>Bob</at> _ok_ # Heading - item 1. item"
    ),
    lines=(
        "Create Jira ticket in MOCK: **bold** [link](https://example.com) www.example.com",
        # inert() leaves these as written. The check shows whether Teams links them.
        "A bare name: example.com/approve, and a longer one: sub.example.com",
        "A bare email: someone@example.com",
        "A look-alike name: аррӏе.com, and with a scheme: https://аррӏе.com",
    ),
    steps=(AskedStep("Approver"),),
    not_deciding=("**Alice** [x](https://example.com)",),
    owner_name="**Alice** [x](https://example.com)",
)
"""A card full of text that must show as typed, with no bold, no heading and no link but the
button. It also holds what inert() leaves alone: a bare name, a longer name, a bare email and a
look-alike name in Cyrillic letters. infra/README.md says to post it to a test channel once,
before TEAMS_WEBHOOK_URL is set, and look at whether Teams links any of them."""


def check_card() -> AdaptiveCard:
    return approval_card(CHECK_NOTICE)


def _agents_said(summary: str) -> str:
    """The agents' summary, labelled, on one line and cut to length.

    It is model text, so it goes last: nothing the platform says can follow it and be mistaken
    for it, and it cannot pose as the action line above it.
    """
    flat = one_line(summary, SUMMARY_LIMIT)
    return f" The agents said: {sentence(flat)}" if flat else ""


def practice_text(notice: ApprovalNotice) -> str:
    """The message in plain words, kept beside the card in the practice copy."""
    return (
        f"A run of the {notice.use_case_name} needs an Approver. "
        + (
            f"It would {listed(notice.actions)}. "
            if notice.actions
            else "Waiting for an Approver. "
        )
        + f"Open the approval page to decide.{_agents_said(notice.summary)}"
    )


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
    """None for a Tell notice and a stopped run, which ask for nothing."""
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

    async def announce(self, notice: ApprovalNotice) -> MessageRef:
        card = approval_card(notice).as_json()
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.teams_stub_messages "
                "(id, ts, channel, text, link, run_id, approval_id, card) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (approval_id) DO NOTHING",
                (
                    new_id("tm"),
                    uow.now,
                    self._channel,
                    practice_text(notice),
                    notice.link,
                    notice.run_id,
                    notice.approval_id,
                    json(card),
                ),
            )
            row = await (
                await uow.conn.execute(
                    "SELECT id, channel FROM orchestration.teams_stub_messages "
                    "WHERE approval_id = %s",
                    (notice.approval_id,),
                )
            ).fetchone()
        assert row is not None
        return MessageRef(channel=row["channel"], id=row["id"], identity=self.identity)

    async def announce_set_up(self, notice: SetUpNotice) -> MessageRef:
        """One message per request. A request that now asks one more Approver shows so on it."""
        card = deploy_card(notice).as_json()
        async with self._db.transaction("orchestration") as uow:
            await uow.conn.execute(
                "INSERT INTO orchestration.teams_stub_messages "
                "(id, ts, channel, text, link, run_id, approval_id, card) "
                "VALUES (%s, %s, %s, %s, %s, NULL, %s, %s) ON CONFLICT (approval_id) DO UPDATE"
                " SET card = EXCLUDED.card, text = EXCLUDED.text, outcome = NULL",
                (
                    new_id("tm"),
                    uow.now,
                    self._channel,
                    practice_deploy_text(notice),
                    notice.link,
                    notice.approval_id,
                    json(card),
                ),
            )
            row = await (
                await uow.conn.execute(
                    "SELECT id, channel FROM orchestration.teams_stub_messages "
                    "WHERE approval_id = %s",
                    (notice.approval_id,),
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

    async def update(self, ref: MessageRef, outcome: ApprovalOutcome) -> None:
        async with self._db.transaction("orchestration") as uow:
            row = await (
                await uow.conn.execute(
                    "SELECT card FROM orchestration.teams_stub_messages WHERE id = %s FOR UPDATE",
                    (ref.id,),
                )
            ).fetchone()
            if row is None:
                raise DispatchFailure(f"the practice Teams copy has no message {ref.id}")
            # A message posted before cards keeps no card, only its outcome.
            card = (
                None
                if row["card"] is None
                else json(with_outcome(AdaptiveCard.model_validate(row["card"]), outcome).as_json())
            )
            await uow.conn.execute(
                "UPDATE orchestration.teams_stub_messages SET card = %s, outcome = %s "
                "WHERE id = %s",
                (card, json({"verdict": outcome.verdict, "by": list(outcome.by)}), ref.id),
            )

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
