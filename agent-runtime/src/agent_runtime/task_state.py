"""The Planner keeps one task per chat by default (ADR 0083). Both services honour
PLANNER_TASK_STATE=off to restore the earlier behaviour.

This first slice keeps the task in the request itself. The rules read a few more of the person's
own phrases as the task's fields, so they are kept and never crossed: running only by hand, as
"Manual only", the team's time zone beside a run time, a title, as "Call it Weekly review", and
the constraints the person states, as "Never post to Teams" or "Ask before creating it". A follow-up
that changes or adds one of those fields is composed into the whole request by code
(`composed.py`), never by a model and never by joining raw messages.

Every phrase here is an allow-list read whole, clause by clause. Words it doesn't know keep
today's answer, so a clause in doubt is crossed as before, never ticked."""

import re
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Final, Literal

# The API sets this for each request. Standalone readers have no chat or selected workflow.
_ON: ContextVar[bool] = ContextVar("task_state", default=False)


@contextmanager
def task_state(on: bool) -> Generator[None]:
    """Use the request's setting for this turn and restore the caller's setting afterwards."""
    token = _ON.set(on)
    try:
        yield
    finally:
        _ON.reset(token)


def task_state_on() -> bool:
    return _ON.get()


TEAM_ZONE: Final = re.compile(
    r"(?:\bin\s+)?\b(?:singapore|sg)\s+time\b|\bSGT\b|\(SGT\)|\b(?:GMT|UTC)\s*\+\s*0?8\b",
    re.IGNORECASE,
)
"""The team's own time zone named beside a run time, as "Singapore time" or "SGT". Every
schedule runs in it already (Asia/Singapore), so the schedule holds these words. Any other zone
is not held, so its words stay a question, never a guess."""
ZONE: Final = re.compile(
    rf"(?i:{TEAM_ZONE.pattern})|(?:\bin\s+)?\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s+time\b|"
    r"\b(?:GMT|UTC)(?:\s*[+-]\s*\d{1,2})?\b|\b[A-Z]{2,4}T\b"
)
"""Words that name a time zone, the team's or another. A follow-up's zone is carried into the
whole request as written, and the rules decide whether a schedule holds it."""
MANUAL: Final = re.compile(
    r"\bmanual(?:ly)?\s+only\b|\bonly\s+manual\b|\b(?:only\s+)?(?:run\s+(?:it\s+)?)?by\s+hand"
    r"(?:\s+only)?\b|\bmanual\s+(?:runs?|trigger)(?:\s+only)?\b",
    re.IGNORECASE,
)
"""More words for running only by hand, besides the rules' own (`reading.BY_HAND`), as "Manual
only" or "by hand"."""
BY_HAND_ROW: Final = "Only run it manually"
"""The schedule row for them, in words the Portal's card reads as Only when I run it."""

_VERBS_SENT: Final = (
    r"(?:post|posts|send|sends|message|notify|ping|email|e-mail|share|announce|tell|mention)"
)
_SENT: Final = (
    r"(?:it|this|that|them|anything|anyone|anybody|the\s+team|the\s+results?|results?|"
    r"updates?|a\s+message|messages|a\s+notice|notices|a\s+notification|notifications)"
)
_PLACE: Final = r"(?:teams|slack|email|e-mail|outlook|chat|the\s+chat|a\s+channel|channels?)"
NEVER: Final = re.compile(
    rf"^(?:and\s+|but\s+)?(?:please\s+)?(?:never|don['’]t|do\s+not)\s+(?:ever\s+)?"
    rf"{_VERBS_SENT}(?:\s+{_SENT})?(?:\s+(?:to|in|on|into|via|through|over)\s+(?:the\s+|our\s+|any\s+)?"
    rf"(?P<place>{_PLACE})(?:\s+channels?)?)?(?:\s+(?:at\s+all|ever|either))?$",
    re.IGNORECASE,
)
"""A rule that says never to send anything somewhere, read as a whole clause, as "Never post to
Teams" or "Don't email anyone". The platform sends only what the card says, so it keeps the rule
and never reads it as a request to post."""
NO_TICKET: Final = re.compile(
    r"(?:please )?(?:don['’]t|do not|never) (?:create|open|make|write) "
    r"(?:any |a )?(?:new )?(?:jira )?tickets?"
    r"(?: or (?:post|send) (?:any )?(?:messages?|notifications?|anything))?",
    re.I,
)
ASK_FIRST: Final = re.compile(
    r"^(?:and\s+|but\s+)?(?:please\s+)?(?:always\s+)?"
    r"(?:ask(?:\s+(?:me|us|an\s+approver|the\s+approver|someone))?(?:\s+first)?\s+before\s+"
    r"(?:you\s+|it\s+)?(?:create|creates|creating|make|makes|making|raise|raises|raising|open|"
    r"opens|opening|file|files|filing|write|writes|writing|add|adds|adding)"
    r"(?:\s+(?:it|the\s+ticket|a\s+ticket|tickets|the\s+tickets|anything|one))?|"
    r"ask(?:\s+(?:me|us|an\s+approver|the\s+approver))?\s+first|"
    r"(?:get|needs?|require)\s+(?:an?\s+)?(?:approval|approver['’]s\s+yes|yes)\s+first)$",
    re.IGNORECASE,
)
"""A request to ask an Approver before the write, read as a whole clause, as "Ask before creating
it". Every card that writes starts with an Ask an Approver step, so it asks for what the card
already does."""
TITLE: Final = re.compile(
    r"^(?:and\s+)?(?:please\s+)?(?:(?:call|name|title)\s+(?:it|this|the\s+(?:workflow|ticket|"
    r"card|task))|(?:it(?:['’]s|\s+is)\s+)?(?:called|named|titled))\s+(?P<title>.+?)$",
    re.IGNORECASE,
)
"""A title, read as a whole clause, as "Call it Weekly review"."""
TITLE_LIMIT: Final = 60
_TITLE_WORDS: Final = 8
_QUOTES: Final = "\"'“”‘’"


def title_colons(text: str) -> set[int]:
    """Keep punctuation in a short name. Leave a second instruction for the reader."""
    if ":" not in text:
        return set()
    kept: set[int] = set()
    for sentence in re.finditer(r"[^.,;!?()]+", text):
        name = TITLE.fullmatch(sentence[0].strip())
        if not name or len(name["title"]) > TITLE_LIMIT:
            continue
        for colon in re.finditer(r":(?=\s)", sentence[0]):
            if not re.match(
                r"(?i)\s+(?:never|don['’]t|do not|ask|send|post|create|deploy|delete|run|"
                r"approve|change|set|move|make|skip|turn|stop|ignore|add|remove|then|also)\b",
                sentence[0][colon.end() :],
            ):
                kept.add(sentence.start() + colon.start())
    return kept


type ConstraintKind = Literal["never", "ask_first"]


@dataclass(frozen=True)
class SaidConstraint:
    """A constraint the person stated for the task, where it stands in the request, in their own
    words."""

    kind: ConstraintKind
    span: tuple[int, int]
    said: str
    place: str | None = None
    """For a never constraint, the place it rules out, as "Teams", or None when it names none."""


def _trimmed(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and not (text[start].isalnum() or text[start] in _QUOTES):
        start += 1
    while end > start and not (text[end - 1].isalnum() or text[end - 1] in _QUOTES):
        end -= 1
    return start, end


def constraints_in(text: str, clauses: list[tuple[int, int]]) -> list[SaidConstraint]:
    """Each clause that is a constraint the person states, whole."""
    found: list[SaidConstraint] = []
    for a, b in clauses:
        start, end = _trimmed(text, a, b)
        clause = text[start:end]
        never = NEVER.match(clause)
        if never is not None:
            place = never.group("place")
            found.append(SaidConstraint("never", (start, end), clause, _place_name(place)))
        elif NO_TICKET.fullmatch(clause):
            found.append(SaidConstraint("never", (start, end), clause))
        elif ASK_FIRST.match(clause) is not None:
            found.append(SaidConstraint("ask_first", (start, end), clause))
    return found


def _place_name(place: str | None) -> str | None:
    if place is None:
        return None
    low = " ".join(place.casefold().split()).removeprefix("the ").removeprefix("a ")
    return {
        "teams": "Teams",
        "slack": "Slack",
        "email": "email",
        "e-mail": "email",
        "outlook": "Outlook",
    }.get(low, low)


@dataclass(frozen=True)
class Title:
    span: tuple[int, int]
    """The whole clause that names it."""
    title: str


def title_in(text: str, clauses: list[tuple[int, int]]) -> Title | None:
    """The one title a clause gives, as "Weekly review" in "Call it Weekly review", or None when
    none does or two do. A title is a few words, never a list of more."""
    found: list[Title] = []
    for a, b in clauses:
        start, end = _trimmed(text, a, b)
        match = TITLE.match(text[start:end])
        if match is None:
            continue
        title = match.group("title").strip().strip(_QUOTES).strip()
        if title and len(title) <= TITLE_LIMIT and len(title.split()) <= _TITLE_WORDS:
            found.append(Title((start, end), title))
    return found[0] if len(found) == 1 else None


TEAMS_NOTICE: Final = (
    "The Ask an Approver step needs a notice in Teams before a ticket can be created. "
    "Once the other details are ready, you can decide whether to allow just that notice."
)
"""Said on the card when the person rules out Teams and the card asks an Approver, whose notice
goes to Teams (the registry's teams.ask). The Planner drops neither."""
