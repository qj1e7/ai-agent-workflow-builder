"""Safe follow-ups (ADR 0042): "and Redis?" after an answer about the watchlist.

The follow-up reads only what the person typed now. The previous turn is client input, so it
decides whether a follow-up applies and nothing more: it never supplies request text. The first
reading always runs first. A name on the watchlist sends the typed words to the read-only question
lane. Any other plausible name becomes the offer to watch it, which the person must tap, only when
the first reading names it as software. A message that only asks to watch "it", as "keep track of
it", is the offer to watch the one software the turn before named, held to a plausible name, which
the person must tap too. Everything else keeps the first answer.

One follow-up is read before any model call: "Help me fix that." right after the stopped run was
shown (C17). It asks for nothing of its own, so it stays with that run, whose card offers the
ways to fix it (`stays_with_the_stopped_run`), and it is never handed on as a task."""

import re
from dataclasses import dataclass
from typing import Final

from agent_runtime.abilities import change_verbs_in, commands_a_change, software_name
from agent_runtime.contract import AnswerRequest, PlannerAnswer, WatchlistAnswer, WhyStoppedAnswer
from agent_runtime.planner import visible_words

FOLLOWS: Final = frozenset({"question", "watchlist"})
NAMES_ONE_SOFTWARE: Final = frozenset({"watchlist", "cant", "question", "remove_software"})
"""The answers whose one software the Portal sends as `previous.software`: a watchlist offer, a
can't with one as its alternative, a question about one software, and a removal of one name."""
ASKED_WHICH_SOFTWARE: Final = "which_software"
FOLLOW_UP: Final = re.compile(
    r"^\s*(?:and|what\s+about|how\s+about)\s+(?P<name>[^?]{1,60}?)\s*\??\s*$", re.IGNORECASE
)
NAME_WORD: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+_#-]*$")
NOT_A_NAME: Final = frozenset(
    {
        *("it", "its", "that", "this", "them", "they", "those", "these", "there", "here", "the"),
        *("same", "one", "ones", "all", "any", "anything", "everything", "something", "nothing"),
        *("none", "else", "more", "other", "another", "also", "too", "again", "now", "then"),
        *("instead", "without", "with", "but", "or", "and", "not", "no", "yes", "if", "please"),
        *("why", "how", "when", "what", "which", "who", "whom", "where", "whose"),
        *("me", "my", "we", "our", "us", "you", "your", "i"),
    }
)
VERSION: Final = "version"


@dataclass(frozen=True)
class FollowUp:
    """The name a follow-up asks about, and whether the watchlist holds it, spelled as it does."""

    name: str
    watched: str | None


def plausible_name(said: str) -> str | None:
    """The name when it is one to three plain words, none a pronoun or question word, with no verb
    that asks for a change. A leading "the" is dropped."""
    row = said.split()
    if row and row[0].casefold() == "the":
        row = row[1:]
    if not 1 <= len(row) <= 3 or any(not NAME_WORD.match(w) for w in row):
        return None
    if any(w.casefold().strip(".") in NOT_A_NAME for w in row):
        return None
    name = " ".join(row)
    if change_verbs_in(name) or commands_a_change(name):
        return None
    return name


def follow_up_of(request: AnswerRequest) -> FollowUp | None:
    """The follow-up the typed words make, or None for the normal path. It needs a previous answer
    of kind question or watchlist, and a watchlist in the facts to tell watched from unwatched."""
    earlier = request.previous
    facts = request.facts
    if earlier is None or earlier.kind not in FOLLOWS or facts is None or facts.watchlist is None:
        return None
    text = visible_words(request.task)
    found = FOLLOW_UP.match(text)
    if found is None or change_verbs_in(text) or commands_a_change(text):
        return None
    name = plausible_name(found.group("name"))
    if name is None:
        return None
    held = {w.name.strip().casefold(): w.name.strip() for w in facts.watchlist}
    return FollowUp(name=name, watched=held.get(name.casefold()))


def watch_offer_of(
    found: FollowUp, read_software: str | None, answer: PlannerAnswer
) -> WatchlistAnswer | None:
    """The offer to watch X, for a follow-up about software the watchlist does not hold. It needs
    the first reading to name X as software, or the first answer to be a watchlist answer for X."""
    wanted = found.name.strip().casefold()
    said = (read_software or "").strip().casefold()
    asked = answer.software if isinstance(answer, WatchlistAnswer) else None
    if wanted not in (said, (asked or "").strip().casefold()):
        return None
    return WatchlistAnswer(word=VERSION, software=found.name)


def named_when_asked(request: AnswerRequest) -> str | None:
    """The software named in answer to "Which software should I watch?", as "LangGraph" typed in
    the box. The previous turn only says the question was asked: the name is the typed words, a
    plausible name and nothing more."""
    earlier = request.previous
    if earlier is None or earlier.kind != ASKED_WHICH_SOFTWARE:
        return None
    return plausible_name(visible_words(request.task).strip(" .!?"))


def named_before(request: AnswerRequest) -> str | None:
    """The one software the turn before named, for a message that only asks to watch "it". Only
    an answer that names one software carries it. The name is client input, so it is held to what
    a typed name must be (`plain_software`)."""
    earlier = request.previous
    if earlier is None or earlier.software is None or earlier.kind not in NAMES_ONE_SOFTWARE:
        return None
    return plain_software(earlier.software)


def plain_software(said: str) -> str | None:
    """The name a later "it" can mean: a plausible name that is software, not a pronoun, a system
    the platform uses or a change."""
    name = plausible_name(visible_words(said).strip())
    return None if name is None else software_name(name)


SHOWED_THE_STOPPED_RUN: Final = "why_stopped"
"""The kind the Portal sends after the answer that showed why a run stopped."""
FIX_THAT: Final = re.compile(
    r"^\W*(?:(?:ok|okay|so|right|then|now)\b\W*)?"
    r"(?:(?:please|pls|kindly|can|could|would|will|you|u|help|me|us|how|do|does|should|i|we|"
    r"to|what|now|then|just)\s+)*"
    r"(?:fix|sort\s+out|sort|solve|resolve|repair|mend|deal\s+with)\s+"
    r"(?:it|that|this|the\s+(?:problem|issue|error|run|step|stop))"
    r"(?:\s+(?:out|up|please|now|then|for\s+me|for\s+us))*\W*$",
    re.IGNORECASE,
)
"""A message that only asks to fix what was just shown, as "Help me fix that.", "How do I fix it?"
or "Can you sort that out?". It names nothing of its own, by an allow-list of words."""


def stays_with_the_stopped_run(request: AnswerRequest) -> WhyStoppedAnswer | None:
    """The stopped run again, for a message that only asks to fix it right after the stopped run
    was shown. That card shows the failed step and why, and offers the ways to fix it: change
    the workflow, report it to support or run it again, each a button the person presses, so
    nothing runs from these words. The previous turn only says the run was shown. The run is the
    one a workflow's name, as the platform sent it, picks out of the turn before, else the one
    the platform shows for "Why did it stop?", so no client words become the answer's."""
    earlier = request.previous
    if earlier is None or earlier.kind != SHOWED_THE_STOPPED_RUN:
        return None
    if FIX_THAT.match(visible_words(request.task)) is None:
        return None
    asked = " ".join(earlier.request.casefold().split())
    names = request.facts.workflow_names() if request.facts is not None else []
    named = {n for n in names if " ".join(n.casefold().split()) in asked}
    return WhyStoppedAnswer(workflow_words=named.pop() if len(named) == 1 else None)
