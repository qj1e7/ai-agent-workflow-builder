"""A request to explain a workflow the person has (ADR 0051, section 6, the registry's
workflows.explain).

Code reads it from the whole message: "explain" and the words that name the workflow, and nothing
else, so a request that asks for more keeps the lanes it had. The words are matched against the
person's workflows as an edit matches them (`name_runs`), else they are the words after
"explain" with the filler around them taken off. "explain why it stopped" and "explain what
happened" stay the why-stopped answer. "what does my workflow do?" asks for the same thing, and
is read only when the words between "what does" and "do" are my, our, this, that or the workflow,
or a workflow's whole name, and the person has a workflow. "Show me what would happen. Don't run
it." asks for the same thing, a preview that runs nothing (C07): each sentence asks what it would
do or says not to run it, by an allow-list, and the person has a workflow (`_preview`).
Explaining changes nothing, so both roles may ask.

The answer is the sentence the workflow's page shows, which the Portal builds, so a request only
to explain one of the person's workflows is read before any model call
(`explain_before_the_model`). Words beside a workflow's name, words that name none of their
workflows, and words that name an approval or a person, wait for the model's reading and its
answer to the skip question first, as every other request does."""

import re
from dataclasses import dataclass
from typing import Final

from agent_runtime.abilities import words
from agent_runtime.contract import ExplainAnswer, PlannerFacts
from agent_runtime.edits import name_runs
from agent_runtime.reading import names_a_person, names_a_yes, trim

type Span = tuple[int, int]

WORDS_LIMIT: Final = 80
LEAD: Final = re.compile(
    r"^\W*(?:(?:hi|hello|hey|ok|okay)\b\W*)?"
    r"(?:(?:please|pls|kindly|can|could|would|will|you|u|just)\s+)*explain\b",
    re.IGNORECASE,
)
"""The request opens with "explain", as "please explain" or "can you explain"."""
ABOUT_A_RUN: Final = re.compile(
    r"\b(?:why|what|how|when|where|whether|stop\w*|fail\w*|broke\w*|wrong|errors?|happen\w*|"
    r"crash\w*)\b",
    re.IGNORECASE,
)
"""Words that ask about a run, as "explain why it stopped", which the why-stopped answer takes."""
EDGE: Final = words(
    "the my our your this that these those a an me us to for please pls kindly workflow "
    "workflows one ones again now thanks thank you cheers"
)
"""Words around a workflow's name that name no workflow, as "to me", "the" or "workflow"."""
POINTING: Final = words("it them")
"""Words that name the workflow in focus, as "explain it"."""
JOINED: Final = re.compile(r"[,;:!?]|\.(?:\s|$)|\b(?:and|then|also|plus|but|or)\b", re.IGNORECASE)
"""A second request beside the explanation, as "and pause it"."""
TOKEN: Final = re.compile(r"[^\W_]+(?:['’.-][^\W_]+)*")
WHAT_IT_DOES: Final = re.compile(
    r"^\W*(?:(?:hi|hello|hey|ok|okay|so)\b\W*)?what\s+(?:does|do)\s+(?P<ref>.+?)\s+"
    r"(?:(?:actually|exactly|really)\s+)?do(?:\s+(?:actually|exactly|again))?\W*$",
    re.IGNORECASE,
)
"""A question about what a workflow does, as "what does my workflow do?"."""
ONE_OF_THEIRS: Final = re.compile(r"(?:my|our|this|that|the)\s+workflow", re.IGNORECASE)
"""The words that point at one of the person's workflows, never "a workflow" or "workflows"."""
LEADING: Final = re.compile(r"^(?:my|our|this|that|the)\s+", re.IGNORECASE)
IT: Final = r"(?:it|this|that|(?:the|my|our)\s+workflow)"
PREVIEW: Final = re.compile(
    r"^(?:(?:ok|okay|so|first|just|please|can|could|would|will|you|u)\s+)*(?:"
    r"(?:show|tell|walk)\s+(?:me|us)\s+(?:through\s+)?what\s+(?:" + IT + r"\s+)?"
    r"(?:would|will)\s+(?:happen|do)"
    r"|what\s+would\s+(?:happen|" + IT + r"\s+do)"
    r"|(?:(?:show|give)\s+(?:me|us)\s+)?an?\s+(?:dry\s+run|preview)(?:\s+of\s+" + IT + r")?"
    r"|preview\s+" + IT + r")"
    r"(?:\s+if\s+(?:it|this|that)\s+ran)?(?:\s+(?:first|please|now))*$",
    re.IGNORECASE,
)
"""A sentence that asks what a workflow would do, as "Show me what would happen" or "What would it
do if it ran?", naming no workflow but the one in focus."""
DONT_RUN: Final = re.compile(
    r"^(?:(?:but|and|just|please|so)\s+)*(?:"
    r"(?:don['’]?t|do\s+not|never)\s+(?:actually\s+|really\s+)?(?:run|start|trigger)"
    r"(?:\s+(?:" + IT + r"|anything))?"
    r"|without\s+(?:actually\s+|really\s+)?(?:running|starting|triggering)"
    r"(?:\s+(?:" + IT + r"|anything))?)"
    r"(?:\s+(?:yet|now|please|for\s+real))*$",
    re.IGNORECASE,
)
"""A sentence that only says not to run it, as "Don't run it" or "without running it"."""
SENTENCES: Final = re.compile(r"[.;:!?,]+|\s+(?:but|and)\s+", re.IGNORECASE)


@dataclass(frozen=True)
class _Read:
    answer: ExplainAnswer
    whole: bool
    """Every word is "explain", filler, "it", or words of the person's workflows' names with
    nothing beside them, so a model's reading could add nothing. Only their names vouch for the
    words, an allow-list: words that name none, as "the setup minus Bob", may leave someone out
    in a way no word list holds, so the model reads them first."""


def explain_of(text: str, facts: PlannerFacts | None) -> ExplainAnswer | None:
    """The explanation the whole request asks for, or None when it asks for anything else."""
    read = _read(text, facts)
    return None if read is None else read.answer


def explain_before_the_model(text: str, facts: PlannerFacts | None) -> ExplainAnswer | None:
    """The explanation code gives with no model call: a request only to explain, with no word
    beside the name of one of the person's workflows, or only "it", and nothing that names an
    approval or a person (`names_a_yes`, `names_a_person`). Anything else is None, and waits for
    the model's reading, so its quote of own work can refuse it."""
    read = _read(text, facts)
    if read is None or not read.whole or _names_an_approval_or_a_person(text):
        return None
    return read.answer


def _names_an_approval_or_a_person(text: str) -> bool:
    """Whether the words name an approval or a person, as the Planner reads a quote, so
    "explain the setup without asking Bob" is the model's to read."""
    return names_a_yes(text) or names_a_person(text, 0, len(text))


def _read(text: str, facts: PlannerFacts | None) -> _Read | None:
    lead = LEAD.match(text)
    if lead is None:
        explained = _what_it_does(text, facts) or _preview(text, facts)
        return None if explained is None else _Read(explained, whole=True)
    start, end = trim(text, lead.end(), len(text))
    found = _named(text, (start, end), facts)
    named = None if found is None else found[0]
    unnamed = text[start:end] if named is None else text[start : named[0]] + text[named[1] : end]
    if ABOUT_A_RUN.search(unnamed):
        return None
    if found is not None and not _content(unnamed):
        (a, b), stored = found
        words = stored or text[a:b]
        if len(words) <= WORDS_LIMIT:
            return _Read(ExplainAnswer(workflow_words=words), whole=True)
    said = _edges_off(text[start:end])
    if all(t.casefold() in POINTING for t in TOKEN.findall(said)):
        return _Read(ExplainAnswer(workflow_words=None), whole=True)
    if JOINED.search(said) or len(said) > WORDS_LIMIT:
        return None
    return _Read(ExplainAnswer(workflow_words=said), whole=False)


def _what_it_does(text: str, facts: PlannerFacts | None) -> ExplainAnswer | None:
    """A question as "what does my workflow do?" names no workflow, so the platform picks the
    one they mean. A workflow's whole name, as "what does the FastAPI release check do?", gives
    that workflow's name as stored, which always fits, and is tried before and after a leading
    "the", "my" and the like, so a name that starts with one matches too. Anything else in the
    middle, as "it", "a workflow", part of a name or a software's name, is no explanation, and
    nor is anything asked by someone with no workflow to explain."""
    asked = WHAT_IT_DOES.match(text)
    if asked is None or facts is None or facts.workflows_in_all() == 0:
        return None
    said = asked.group("ref")
    if ONE_OF_THEIRS.fullmatch(" ".join(said.split())):
        return ExplainAnswer(workflow_words=None)
    stored = {_plain(name): name for name in facts.workflow_names()}
    for name in (said, LEADING.sub("", said, count=1)):
        if _plain(name) in stored:
            return ExplainAnswer(workflow_words=stored[_plain(name)])
    return None


def _preview(text: str, facts: PlannerFacts | None) -> ExplainAnswer | None:
    """A request to see what the workflow in focus would do without running it, as "Show me what
    would happen. Don't run it.": the explanation is that preview, and it runs, sends and changes
    nothing (C07). Every sentence either asks what it would do (`PREVIEW`) or only says not to run
    it (`DONT_RUN`), and one asks. Anything beside them, and anyone with no workflow, keeps the
    lanes it had."""
    if facts is None or facts.workflows_in_all() == 0:
        return None
    said = [" ".join(s.split()) for s in SENTENCES.split(text)]
    said = [s for s in said if s]
    if not any(PREVIEW.match(s) for s in said):
        return None
    if not all(PREVIEW.match(s) or DONT_RUN.match(s) for s in said):
        return None
    return ExplainAnswer(workflow_words=None)


def _plain(name: str) -> str:
    return " ".join(name.casefold().split())


def _named(text: str, within: Span, facts: PlannerFacts | None) -> tuple[Span, str | None] | None:
    """The longest stretch of the request that names one of the person's workflows, with that
    workflow's name as stored when the stretch says all of it. Casefolding can make the typed
    words longer than the name ("Strasse" for "Straße"), and the stored name always fits."""
    names = facts.workflow_names() if facts is not None else []
    runs = [
        (r, name if _words(text[r[0] : r[1]]) == _words(name) else None)
        for name in names
        for r in name_runs(text, name)
        if within[0] <= r[0] and r[1] <= within[1]
    ]
    return max(runs, key=lambda run: (run[0][1] - run[0][0], -run[0][0]), default=None)


def _words(name: str) -> list[str]:
    return [t.casefold() for t in TOKEN.findall(name)]


def _content(said: str) -> list[str]:
    return [t for t in TOKEN.findall(said) if t.casefold() not in EDGE]


def _edges_off(said: str) -> str:
    """The words with the filler at either end taken off, as "the" or "to me"."""
    kept = [m for m in TOKEN.finditer(said) if m.group(0).casefold() not in EDGE]
    return said[kept[0].start() : kept[-1].end()] if kept else ""
