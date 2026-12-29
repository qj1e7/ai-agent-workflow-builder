"""The composed request (ADR 0083, decisions 3 and 5), behind `PLANNER_TASK_STATE`.

A follow-up after a set-up card, or after the Planner's own clarifying question, often changes
one detail of the task before: "Call it Weekly review.", "No, Mondays. Keep everything else.",
"Make it 10 am instead", "Only bugs" or "Put the ticket in OPS". Code, never a model, builds the
whole request from the task before and the follow-up. It keeps the task before as it was and
replaces only the field phrases the follow-up changes: the day, the time and the time zone of the
schedule, running only by hand, the title, the Jira project, the project the new ticket goes in,
what the search looks for (the kinds of ticket, open or done, and how long since an update), and
the constraints the person states. Each new value is located in the follow-up's own words. Words
that only steer, as "No," or "Keep everything else", add nothing. Raw earlier messages are never
joined into an instruction. A change whose phrase code can't find in the task before, as "Only
bugs" for a task that searches nothing, is no change code can make, so nothing is composed.

The composed request is then read like a typed one: the word rule, a fresh reading, the skip
verdict and the coverage check. A follow-up that holds anything else, as a new task or a
question, is not composed, and gets today's answer.

The task before is `previous.request`: the composed request of the turn before when it had one,
or what was typed. With the same setting on, platform-api builds `previous` from the task state
it keeps for the chat, so a client can't forge it. The answer names the fields that changed
(`Answered.changed`), never their values, for the turn's trace (decision 9)."""

import re
from dataclasses import dataclass, field
from typing import Final, Literal

from agent_runtime.contract import AnswerRequest, CurrentPlan, TaskField, UnderstoodRow
from agent_runtime.planner import visible_words
from agent_runtime.reading import (
    BY_HAND,
    CREATE_PHRASE,
    JIRA_TICKET,
    NOT_BY_HAND,
    NOT_UPDATED,
    STATUS_VOCAB,
    WHEN_VOCAB,
    PlaceRead,
    SearchRead,
    StatusRead,
    TicketRead,
    clauses_of,
    render_place,
    render_search,
    render_ticket,
    schedule_phrases,
)
from agent_runtime.task_state import (
    ASK_FIRST,
    MANUAL,
    NEVER,
    TITLE,
    ZONE,
    constraints_in,
    title_colons,
    title_in,
)

COMPOSED_LIMIT: Final = 2000
"""As long as a typed request may be."""
FOLLOWS: Final = frozenset({"setup_card", "part", "cant", "reply_clarify"})
"""The answers a follow-up may change the task of: a set-up card, a card with a part it can't
do, a can't, and the Planner's own clarifying question. A question answered, a refusal or a
watch offer is none."""
NEEDS_A_TASK_BEFORE: Final = frozenset({"cant", "reply_clarify"})
"""Answers that may follow a question rather than a task, so the request before must not be one
itself."""

type FieldName = TaskField

QUESTION: Final = re.compile(
    r"\?\s*$|^\s*(?:which|what|what's|how|is|are|do|does|did|when|why|who|whose|can|could|"
    r"would|will|should)\b",
    re.IGNORECASE,
)
"""A message that asks something, which is never a change to the task."""
CLAUSE_SPLIT: Final = re.compile(
    r"[,;:.!?]+(?=\s|$)|\s+(?:and|but|then|also|plus)\s+", re.IGNORECASE
)
STEERS: Final = re.compile(
    r"^(?:(?:no(?!\s+(?:updates?|activity)\b)|nope|nah|actually|oh|ok|okay|yes|yeah|yep|sure|"
    r"sorry|hmm|well|wait|also|and|but|then|please|pls|instead|rather|right|great|thanks|"
    r"thank\s+you|cheers|oops|correction|change\s+of\s+plan|on\s+second\s+thought)\b[\s,]*)+",
    re.IGNORECASE,
)
"""Words at the start of a clause that only steer, as "No," or "Actually". The "No" of "No
updates for 10 days" says what to look for, so it stays."""
TRAILS: Final = re.compile(
    r"(?:[\s,]+(?:instead|please|pls|thanks|thank\s+you|then|too|as\s+well|rather|now|"
    r"from\s+now\s+on))+$",
    re.IGNORECASE,
)
KEEPS_THE_REST: Final = re.compile(
    r"^(?:(?:please\s+)?(?:keep|leave)\s+(?:everything|all|the\s+rest|anything)\s*(?:else)?"
    r"(?:\s+(?:the\s+same|as\s+it\s+is|as\s+is|unchanged|as\s+before))?|"
    r"(?:everything|all|the\s+rest)\s+(?:else\s+)?(?:stays?|remains?|is)\s+(?:the\s+same|as\s+it\s+"
    r"is|as\s+is|fine|unchanged|ok|okay)|same\s+as\s+before|otherwise\s+the\s+same|"
    r"(?:nothing|don['’]t\s+change\s+anything)\s+else(?:\s+changes)?)$",
    re.IGNORECASE,
)
"""A clause that says nothing else changes, as "Keep everything else". It changes nothing."""
KEEP_CLOCK: Final = re.compile(
    r"(?:(?:keep|leave) (?:the |that )?(?:same )?(?:time|hour|clock)"
    r"(?: alone| unchanged| as (?:it is|before)| the same)?|(?:at )?(?:the )?same (?:time|hour))",
    re.I,
)
ADDS: Final = re.compile(
    r"^\s*(?:and|also|plus)\b|\b(?:too|as\s+well|also|besides)[\s.!]*$", re.IGNORECASE
)
"""Words that add to what was there, as "and ... too", rather than replace it."""
LEADS_A_CHANGE: Final = re.compile(
    r"^(?:(?:can\s+you\s+|please\s+)?(?:make|change|move|set|switch|put|shift|push|bring)\s+"
    r"(?:it|that|this|the\s+(?:schedule|time|day))?\s*(?:back\s+)?(?:to|for)?\s*|"
    r"(?:have\s+it|let\s+it|it\s+should|run\s+it|do\s+it)\s+(?:run\s+)?|"
    r"(?:the\s+)?(?:day|time|schedule)\s+(?:is|should\s+be|to\s+be)\s+)",
    re.IGNORECASE,
)
"""Words that lead a change to when it runs, as "Make it" in "Make it 10 am instead"."""
DAY_NAMES: Final = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
DAY: Final = re.compile(
    rf"\b(?:(?P<lead>every|each|on)\s+)?(?P<name>{DAY_NAMES})(?P<plural>s)?\b|"
    r"\b(?:every|each)\s+(?:day|weekday|morning|week)\b|\bdaily\b|\bweekdays\b|\bweekly\b|"
    rf"\b(?:{DAY_NAMES})\s+to\s+(?:{DAY_NAMES})\b",
    re.IGNORECASE,
)
"""The day a schedule runs on, or how often: "Mondays", "every Friday", "every day" or
"weekdays"."""
TIME: Final = re.compile(
    r"(?:\bat\s+)?\b\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm)\b|(?:\bat\s+)?\b(?:[01]?\d|2[0-3]):[0-5]\d\b|"
    r"(?:\bat\s+)?\b(?:noon|midday)\b|\bat\s+\d{1,2}\b",
    re.IGNORECASE,
)
"""The time it runs at, as "at 9 am", "10am" or "16:00", with its "at"."""
LINKS: Final = frozenset({"at", "on", "in", "every", "each", "the", "and", "from", "now", "time"})
"""Words a schedule change may hold besides its day, time and zone."""
PLACE_LEAD: Final = r"(?i:(?:in|for|to|into|under|project)\s+(?:the\s+)?(?:project\s+)?)"
KEY: Final = r"[A-Z][A-Z0-9]{1,9}"
PROJECT_CHANGE: Final = re.compile(
    rf"^(?i:(?:put|create|make|file|raise|open)\s+(?:it|them|the\s+ticket)\s+)?(?i:use\s+)?"
    rf"{PLACE_LEAD}?(?P<key>{KEY})(?i:\s+project)?(?i:\s+instead)?$"
)
"""A clause that only names the Jira project, as "In OPS instead" or "Use OPS". The key is in
capitals, as Jira writes it."""
PROJECT_IN: Final = re.compile(rf"\b{PLACE_LEAD}(?P<key>{KEY})\b")
"""Where the task before names its Jira project, as "for KAN"."""
DESTINATION_CHANGE: Final = re.compile(
    r"^(?i:(?:(?:please\s+)?(?:put|create|make|file|raise|open|add|log|write)\s+(?:it|them|"
    r"the\s+(?:new\s+)?(?:ticket|issue|result|results|summary|list|report))|(?:the\s+)?"
    r"(?:new\s+)?(?:ticket|issue)(?:\s+(?:goes|should\s+go))?)\s+(?:in|into|under)\s+"
    rf"(?:the\s+)?(?:project\s+)?)(?P<key>{KEY})(?i:\s+project)?$"
)
"""A clause that names only the Jira project the new ticket goes in, as "Put the ticket in OPS".
The project the search looks in stays as it was."""
PLACED_AFTER: Final = re.compile(
    rf"\s+(?i:in|into|under|for|to)\s+(?i:the\s+)?(?i:jira\s+)?(?i:project\s+)?(?P<key>{KEY})"
    r"(?![\w-])"
)
"""The project named right after the task's words for the new ticket, as "in KAN" after "in one
new ticket"."""
KEY_INSIDE: Final = re.compile(rf"(?<![\w-]){KEY}(?![\w-])")
"""A project key inside the task's words for the new ticket, as SVC in "one SVC ticket"."""

# What the search looks for: the kinds of ticket, whether they are open or done, and how long
# since their last update. Each is an allow-list read whole, so anything else is not composed.

TYPE_WORD: Final = (
    r"(?:bugs?|tasks?|stor(?:y|ies)|epics?|sub-?tasks?|incidents?|improvements?|defects?)"
)
"""A kind of ticket: one of Jira's own issue types, as `reading.ISSUE_TYPES` names them."""
TYPE_LIST: Final = (
    rf"\b{TYPE_WORD}(?:(?:\s*,\s*(?:and\s+|or\s+)?|\s+(?:and|or|&)\s+|\s*/\s*){TYPE_WORD})*\b"
)
"""One kind of ticket, or a list of them, as "bugs and tasks"."""
TYPES: Final = re.compile(TYPE_LIST, re.IGNORECASE)
STATUS_SAID: Final = (
    r"(?:open|unresolved|outstanding|unfinished|pending|to-?do|closed|done|resolved|finished|"
    r"completed|fixed)"
)
"""The words a follow-up may use for open or done tickets."""
_STATUS_ANY: Final = "|".join(
    re.escape(w) for w in sorted({w for v in STATUS_VOCAB.values() for w in v}, key=len)[::-1]
)
STATUS_IN: Final = re.compile(rf"(?<![\w-])(?:{_STATUS_ANY})(?![\w-])", re.IGNORECASE)
"""Any word the rules read as open or done, wherever it stands in the task before."""
SEARCH_NOUN: Final = re.compile(
    rf"(?<![\w-])(?:(?P<status>{_STATUS_ANY})\s+)?(?P<noun>{TYPE_LIST}|tickets|issues)(?![\w-])",
    re.IGNORECASE,
)
"""Where the task before says what it looks for, as "open bugs" or "tickets", with the status
right before it. A ticket in the singular is the one the task makes, never what it looks for."""
SEARCH_LEAD: Final = (
    r"(?:(?:can\s+you\s+|please\s+)?(?:(?:make|change|switch|set)\s+(?:it|that|this|the\s+"
    r"search)\s+(?:to\s+)?|(?:switch|change)\s+to\s+|(?:look\s+for|search\s+for|find|list|"
    r"show)\s+))?"
)
SEARCH_CHANGE: Final = re.compile(
    rf"^{SEARCH_LEAD}(?:(?:only|just)\s+)?(?:the\s+)?(?:(?P<status>{STATUS_SAID})\s+)?"
    rf"(?P<noun>{TYPE_LIST}|tickets|issues|ones)(?:\s+only)?$",
    re.IGNORECASE,
)
"""A clause that only says which tickets to look for, as "Only bugs", "Bugs and tasks", "Closed
ones" or "Open tickets only"."""
_COUNT: Final = (
    r"(?:\d{1,4}|an?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
    r"fourteen|fifteen|twenty|thirty)"
)
AGE: Final = (
    r"(?:with\s+)?(?:no\s+(?:updates?|activity)|not\s+(?:been\s+)?(?:updated|touched)|"
    r"(?:that\s+)?(?:have|has)\s*n['’]?t\s+been\s+(?:updated|touched)|untouched|without\s+"
    r"(?:an?\s+|any\s+)?updates?)\s+(?:for|in)\s+(?:(?:the\s+)?(?:last|past)\s+)?"
    rf"(?:(?:over|more\s+than)\s+)?{_COUNT}\s+(?:days?|weeks?|months?)"
)
"""How long since a ticket's last update, as "not updated for 10 days" or "with no update for
two weeks". A span with no number, as "for a while", is no change code can make."""
AGE_CHANGE: Final = re.compile(
    rf"^(?:(?:only\s+)?(?:the\s+)?(?:ones|tickets|issues)\s+)?(?P<age>{AGE})$", re.IGNORECASE
)
AGE_IN: Final = re.compile(rf"(?<![\w-]){AGE}(?![\w-])", re.IGNORECASE)
_UPDATE_ANY: Final = "|".join(
    re.escape(w) for w in sorted(WHEN_VOCAB["updated"] | NOT_UPDATED, key=len)[::-1]
)
UPDATE_IN: Final = re.compile(rf"(?<![\w-])(?:{_UPDATE_ANY})(?![\w-])", re.IGNORECASE)
"""Any word the rules read as an update, wherever it stands in the task before."""


@dataclass(frozen=True)
class _When:
    day: str | None = None
    time: str | None = None
    zone: str | None = None


@dataclass(frozen=True)
class _Search:
    """What the search looks for, each part in the follow-up's words. A noun of None keeps the
    kinds of ticket, as "ones" in "Closed ones" does."""

    status: str | None = None
    noun: str | None = None
    age: str | None = None


@dataclass
class _Change:
    """What a follow-up changes, each value in its own words."""

    when: _When | None = None
    by_hand: str | None = None
    title: str | None = None
    project: str | None = None
    destination: str | None = None
    search: _Search | None = None
    constraints: list[str] = field(default_factory=list[str])

    @property
    def fields(self) -> tuple[FieldName, ...]:
        named: list[FieldName] = []
        if self.when is not None:
            named.append("schedule")
        if self.by_hand is not None:
            named.append("by_hand")
        if self.title is not None:
            named.append("title")
        if self.project is not None:
            named.append("project")
        if self.destination is not None:
            named.append("destination")
        if self.search is not None:
            named.append("look_for")
        if self.constraints:
            named.append("constraint")
        return tuple(named)


@dataclass(frozen=True)
class Composed:
    """The whole request code built, and the fields the follow-up changed."""

    request: str
    changed: tuple[FieldName, ...]
    filled: tuple[UnderstoodRow, ...] = ()


def composed_request(request: AnswerRequest) -> Composed | None:
    """The whole request a follow-up comes to, or None when the follow-up is no change to the
    task before, so it gets today's answer."""
    plan = request.facts.current_plan if request.facts else None
    before = request.previous
    if plan is not None:
        # A question and its answer can be the most recent exchange. Neither is a task.
        task = visible_words(plan.request)
        now = correction_words(request.task)
        if (pair := different_projects(plan)) and (one := _for_both(plan, pair, now, request)):
            return one
        if summary_pending(plan):
            if request.changes_workflows and (source := _summary_source(plan, now)):
                return source
            if request.changes_workflows and (ticket := _summary_ticket(plan, now)):
                return ticket
            if project_without_ticket(now):
                return None
        if completed := _missing_search(plan, now) or _missing_destination(plan, now):
            return completed
    elif before is not None and before.kind in FOLLOWS:
        task = visible_words(before.request)
        if before.kind in NEEDS_A_TASK_BEFORE and QUESTION.search(task):
            return None
        now = visible_words(request.task)
    else:
        return None
    if not task or QUESTION.search(now):
        return None
    change = change_of(now)
    if change is None or not change.fields or change_of(task) is not None:
        # Nothing changes, or the request before is itself only a change, with no task in it,
        # as when the Portal sent the follow-up before rather than the request it composed.
        return None
    if (
        change.project is not None
        and plan is not None
        and any(row.kind == "where" and row.state == "missing" for row in plan.rows)
        and any(_creates_ticket(row) for row in plan.rows)
    ):
        # A short project reply that couldn't fill the destination must never replace the search.
        return None
    whole = _applied(task, change)
    if whole is None or len(whole) > COMPOSED_LIMIT:
        return None
    return Composed(whole, change.fields)


_SUGGEST = re.compile(
    r"^(?:(?:could|can|would|will) (?:you|we) (?:please )?|let['’]s |(?:how|what) about "
    r"|i(?:['’]d| would) (?:prefer|rather (?:do|have)) |i meant )"
    r"(?P<proposal>.+?)\??$",
    re.IGNORECASE,
)
_PREFERENCE = re.compile(
    r" (?:works? (?:better )?for (?:me|us)|would work better|would be better|suits me better)$",
    re.IGNORECASE,
)


def correction_words(words: str) -> str:
    """Polite requests and suggestions can revise a tentative card. Only remove the conversational
    wrapper if the entire remainder is a supported field change. Never do this for a saved edit."""
    text = visible_words(words)
    lead = re.sub(
        r"^(?:(?:oh|sorry|actually|wait|ok(?:ay)?|please)[, ]+(?:and )?)+", "", text, flags=re.I
    )
    suggestion = _SUGGEST.fullmatch(lead)
    proposal = suggestion["proposal"] if suggestion else lead
    proposal = _PREFERENCE.sub("", proposal.rstrip(".!"))
    proposal = re.sub(
        r"^rename (?:it|this|the (?:plan|workflow)) (?:to )?", "Call it ", proposal, flags=re.I
    )
    proposal = re.sub(
        r"^(?:go (?:with|for)|do|try|use|have it at) ", "", proposal, flags=re.IGNORECASE
    )
    if change_of(proposal) is not None and not QUESTION.search(proposal):
        return proposal
    return text


def change_of(words: str) -> _Change | None:
    """What the words change, when every clause of them is a field phrase or only steers, or
    None when any clause is anything else."""
    change = _Change()
    keep_clock = False
    for raw in _clauses(words):
        clause = TRAILS.sub("", STEERS.sub("", raw.strip())).strip()
        if not clause or KEEPS_THE_REST.match(clause):
            continue
        if KEEP_CLOCK.fullmatch(clause):
            keep_clock = True
            continue
        if ADDS.search(raw) and _search_of(clause) is not None:
            # "And the open ones too" adds to the search, which a replaced phrase can't say.
            return None
        if not _took(clause, change):
            return None
    if keep_clock and (change.by_hand or (change.when and (change.when.time or change.when.zone))):
        return None
    return change


def _clauses(words: str) -> list[str]:
    """The words cut into clauses, never inside a list of kinds of ticket, so "Bugs and tasks"
    stays one clause."""
    lists = [m.span() for m in TYPES.finditer(words)]
    title_marks = title_colons(words)
    cuts = [
        m
        for m in CLAUSE_SPLIT.finditer(words)
        if m.start() not in title_marks and not any(a < m.start() < b for a, b in lists)
    ]
    found: list[str] = []
    at = 0
    for cut in cuts:
        found.append(words[at : cut.start()])
        at = cut.end()
    found.append(words[at:])
    return found


def _took(clause: str, change: _Change) -> bool:
    """Whether the clause is one field phrase, which `change` takes. Two values for one field
    are no change code can make."""
    if NEVER.match(clause) or ASK_FIRST.match(clause):
        change.constraints.append(clause)
        return True
    titled = TITLE.match(clause)
    if titled is not None:
        title = title_in(clause, [(0, len(clause))])
        if title is None or change.title is not None:
            return False
        change.title = clause
        return True
    hand = _by_hand(clause)
    if hand is not None:
        if change.by_hand is not None or change.when is not None:
            return False
        change.by_hand = hand
        return True
    destination = DESTINATION_CHANGE.match(clause)
    if destination is not None:
        if change.destination is not None:
            return False
        change.destination = destination.group("key")
        return True
    search = _search_of(clause)
    if search is not None:
        change.search = _merged_search(change.search, search)
        return change.search is not None
    project = PROJECT_CHANGE.match(clause)
    if project is not None and DAY.search(clause) is None:
        if change.project is not None:
            return False
        change.project = project.group("key")
        return True
    when = _when_of(clause)
    if when is None or change.by_hand is not None:
        return False
    change.when = _merged(change.when, when)
    return change.when is not None


def _search_of(clause: str) -> _Search | None:
    """What a clause says to look for, when that is all it says."""
    aged = AGE_CHANGE.match(clause)
    if aged is not None:
        return _Search(age=aged.group("age"))
    found = SEARCH_CHANGE.match(clause)
    if found is None:
        return None
    status, noun = found.group("status"), found.group("noun")
    if status is None and noun.casefold() in ("tickets", "issues", "ones"):
        # "Tickets" alone names nothing to change.
        return None
    return _Search(status=status, noun=None if noun.casefold() == "ones" else noun)


def _merged_search(before: _Search | None, now: _Search) -> _Search | None:
    """Two clauses that each say part of what to look for, or None when both say one part."""
    if before is None:
        return now
    if (before.status and now.status) or (before.noun and now.noun) or (before.age and now.age):
        return None
    return _Search(before.status or now.status, before.noun or now.noun, before.age or now.age)


def _by_hand(clause: str) -> str | None:
    lead = LEADS_A_CHANGE.match(clause)
    rest = clause[lead.end() :] if lead is not None else clause
    for pattern in (BY_HAND, MANUAL):
        found = pattern.fullmatch(rest.strip())
        if found is not None and NOT_BY_HAND.search(rest) is None:
            return rest.strip()
    return None


def _when_of(clause: str) -> _When | None:
    """The day, the time and the time zone a clause names, when it names nothing else."""
    lead = LEADS_A_CHANGE.match(clause)
    rest = clause[lead.end() :] if lead is not None else clause
    days, times, zones = list(DAY.finditer(rest)), list(TIME.finditer(rest)), []
    left = rest
    for found in [*days, *times]:
        left = left.replace(found.group(0), " ", 1)
    zones = list(ZONE.finditer(left))
    for found in zones:
        left = left.replace(found.group(0), " ", 1)
    if len(days) > 1 or len(times) > 1 or len(zones) > 1 or not (days or times or zones):
        return None
    if any(w.casefold() not in LINKS for w in re.findall(r"[\w'’]+", left)):
        return None
    return _When(
        day=_day_words(days[0]) if days else None,
        time=_time_words(times[0].group(0)) if times else None,
        zone=zones[0].group(0).strip() if zones else None,
    )


def _merged(before: _When | None, now: _When) -> _When | None:
    if before is None:
        return now
    if (before.day and now.day) or (before.time and now.time) or (before.zone and now.zone):
        return None
    return _When(before.day or now.day, before.time or now.time, before.zone or now.zone)


def _day_words(found: re.Match[str]) -> str:
    """The day as the request writes it: a day of the week capitalised, and one on its own made
    a day it runs every week, as "Monday" is "every Monday"."""
    said = " ".join(found.group(0).split())
    name = found.group("name")
    if name is None:
        return said
    day = name.capitalize() + (found.group("plural") or "")
    lead = (found.group("lead") or "").casefold()
    if found.group("plural") and lead in ("", "on"):
        return day
    return f"{'each' if lead == 'each' else 'every'} {day}"


def _time_words(said: str) -> str:
    said = " ".join(said.split())
    return "at " + (said[3:] if said.casefold().startswith("at ") else said)


# Building the whole request from the task before.


def _applied(task: str, change: _Change) -> str | None:
    whole = task
    if change.when is not None:
        whole = _with_when(whole, change.when)
        if whole is None:
            return None
    if change.by_hand is not None:
        whole = _with_by_hand(whole, change.by_hand)
        if whole is None:
            return None
    if change.project is not None:
        whole = _with_project(whole, change.project)
        if whole is None:
            return None
    if change.destination is not None:
        whole = _with_destination(whole, change.destination)
        if whole is None:
            return None
    if change.search is not None:
        whole = _with_search(whole, change.search)
        if whole is None:
            return None
    if change.title is not None:
        whole = _with_title(whole, change.title)
    for constraint in change.constraints:
        if constraint.casefold() not in whole.casefold():
            whole = _with_sentence(whole, constraint)
    return _tidied(whole)


def _schedule_stretch(task: str) -> tuple[int, int] | None | Literal[False]:
    """Where the task before says when it runs, with a time zone right after it, None when it
    says nothing of it, or False when it says it in two places, which code can't pick from."""
    phrases = schedule_phrases(task)
    if len(phrases) > 1:
        return False
    if not phrases:
        return None
    start, end = phrases[0]
    zone = ZONE.match(task, end + 1) if task[end : end + 1] == " " else None
    return (start, zone.end()) if zone is not None else (start, end)


def schedule_in(task: str) -> str | None:
    """The whole explicit schedule in a checked composition. Do not choose among several."""
    stretch = _schedule_stretch(task)
    if stretch is False:
        return None
    if stretch is None:
        hand = _by_hand_in(task)
        return hand.group() if hand else None
    return task[stretch[0] : stretch[1]]


def _by_hand_in(task: str) -> re.Match[str] | None:
    for pattern in (BY_HAND, MANUAL):
        for found in pattern.finditer(task):
            if NOT_BY_HAND.search(_sentence_around(task, found.start())) is None:
                return found
    return None


def _sentence_around(text: str, at: int) -> str:
    start = max(text.rfind(m, 0, at) for m in ".!?")
    ends = [i for i in (text.find(m, at) for m in ".!?") if i >= 0]
    return text[start + 1 : min(ends) if ends else len(text)]


def _with_when(task: str, when: _When) -> str | None:
    stretch = _schedule_stretch(task)
    if stretch is False:
        return None
    if stretch is None:
        hand = _by_hand_in(task)
        said = _when_words(when)
        if said is None:
            return None
        if hand is not None:
            words = _capitalised(said) if _starts_a_sentence(task, hand.start()) else said
            return task[: hand.start()] + words + task[hand.end() :]
        return _with_sentence(task, said)
    start, end = stretch
    phrase = task[start:end]
    edits: list[tuple[int, int, str]] = []
    day = DAY.search(phrase)
    time = TIME.search(phrase)
    zone = ZONE.search(phrase)
    if when.day is not None:
        if day is not None:
            edits.append((day.start(), day.end(), when.day))
        else:
            edits.append((0, 0, f"{when.day} "))
            # The words after it no longer start the sentence, as "At 8am" in "every Monday at
            # 8am".
            lead = re.match(r"(?:At|On|Every|Each|Daily)\b", phrase)
            if lead is not None:
                phrase = phrase[:1].lower() + phrase[1:]
    if when.time is not None:
        if time is not None:
            edits.append((time.start(), time.end(), when.time))
        else:
            at = day.end() if day is not None else len(phrase)
            edits.append((at, at, f" {when.time}"))
    if when.zone is not None:
        if zone is not None:
            edits.append((zone.start(), zone.end(), when.zone))
        else:
            at = time.end() if time is not None else len(phrase)
            edits.append((at, at, f" {when.zone}"))
    # Apply right to left. Insertions at the same point must keep their original order,
    # so "at 9 am" still comes before "Singapore time" when both are new.
    for a, b, words in reversed(sorted(edits, key=lambda e: e[:2])):
        phrase = phrase[:a] + words + phrase[b:]
    if _starts_a_sentence(task, start):
        phrase = _capitalised(phrase)
    return task[:start] + phrase + task[end:]


def _starts_a_sentence(text: str, at: int) -> bool:
    before = text[:at].rstrip()
    return not before or before[-1] in ".!?"


def _when_words(when: _When) -> str | None:
    """A new schedule in words, for a task before that has none. A zone needs a day or a time
    to stand beside."""
    if when.day is None and when.time is None:
        return None
    return " ".join(w for w in (when.day, when.time, when.zone) if w)


def _with_by_hand(task: str, said: str) -> str | None:
    stretch = _schedule_stretch(task)
    if stretch is False:
        return None
    if isinstance(stretch, tuple):
        start, end = stretch
        rest = re.sub(r"^[\s,;:]+", "", task[end:])
        if _starts_a_sentence(task, start):
            # A schedule in its own sentence takes its closing mark with it.
            rest = _capitalised(rest.lstrip(".!? "))
        task = f"{task[:start]}{rest}"
    if _by_hand_in(task) is not None:
        return task
    return _with_sentence(task, said)


def _with_project(task: str, key: str) -> str | None:
    """The task before with its one Jira project swapped for the new one, everywhere it names
    it, or the new one added when it names none. A task that names two projects can't say
    which one changes. A ticket's own key, as KAN-12, stays as it was."""
    named = {m.group("key") for m in PROJECT_IN.finditer(task)}
    if len(named) > 1:
        return None
    if not named:
        return _with_sentence(task, f"Put it in {key}")
    (old,) = named
    return re.sub(rf"\b{re.escape(old)}\b(?!-\d)", key, task)


_SEARCH_REPLY = re.compile(
    rf"(?i:(?:just |only )?(?:(?P<status>{STATUS_SAID}) )?(?P<jira>jira )?"
    rf"(?P<noun>{TYPE_LIST}|tickets|issues))"
    rf"(?:(?i: in (?:jira )?(?:project )?)(?P<project>{KEY}))?"
)


def search_reply(words: str) -> SearchRead | None:
    """One whole Jira filter. Build it from checked fields, never from a raw earlier turn."""
    match = _SEARCH_REPLY.fullmatch(words.rstrip(".!"))
    if not match:
        return None
    noun = match["noun"]
    kinds = re.findall(TYPE_WORD, noun, re.I)
    if len(kinds) > 3 or not (kinds or match["status"]):
        return None
    status = (match["status"] or "").lower()
    state: StatusRead | None = next(
        (s for s, vocab in STATUS_VOCAB.items() if status in vocab), None
    )
    if status and state is None:
        return None
    key = match["project"]
    phrase = f"{status} {'Jira ' if match['jira'] else ''}{noun.lower()}".lstrip()
    if key:
        phrase += f" in {key}"
    return SearchRead(status=state, issue_types=kinds, project=key, said=phrase)


def _missing_search(plan: CurrentPlan, words: str) -> Composed | None:
    """A short answer to a vacant Jira search. Do not interpret a command, a new destination,
    a negation or an additional condition as a filter. Make an inferred project visible."""
    if plan.partial or (
        "jira" not in plan.request.casefold()
        and not any(
            row.kind == "do" and row.text == JIRA_TICKET and row.state == "understood"
            for row in plan.rows
        )
    ):
        return None
    sources = [row for row in plan.rows if row.kind == "look_for"]
    if len(sources) != 1 or sources[0].state != "missing":
        return None
    read = search_reply(words)
    if read is None:
        return None
    key = read.project
    phrase = read.said
    inferred = key is None
    if key is None:
        named = _projects_named(plan.request)
        if len(named) != 1:
            return None
        key = next(iter(named))
        if not any(
            row.kind == "where" and row.state == "understood" and re.search(rf"\b{key}\b", row.text)
            for row in plan.rows
        ):
            return None
        phrase += f" in {key}"
        read = read.model_copy(update={"project": key, "said": phrase})
    row = render_search(read, phrase).row
    if row.state != "understood" or not row.text.endswith(f" in {key}"):
        return None
    if inferred:
        row = row.model_copy(
            update={
                "state": "changed",
                "note": f"I used {key}, the project you chose for the new ticket.",
            }
        )
    whole = _with_sentence(plan.request, f"Look for {phrase}")
    return Composed(whole, ("look_for",), (row,)) if len(whole) <= COMPOSED_LIMIT else None


SAME_PROJECT: Final = re.compile(
    r"(?:(?:put (?:it|the ticket) in|use|in) )?(?:the )?same (?:project|one)(?:,? please)?",
    re.I,
)


_SUMMARY_TICKET = re.compile(
    r"(?i:(?:(?:can|could|would) you )?(?:please )?"
    r"(?:(?:put|write|save) (?:it|that|the (?:result|summary|report)) in |"
    r"(?:create|draft|make|file) |in )?(?:a|one) (?:new )?(?:jira )?ticket "
    r"(?:in|for) (?:the )?(?:project )?)"
    rf"(?P<key>{KEY}|(?i:same project))[.!]?"
)


BOTH_STEPS: Final = "Which project should I use for both steps?"
_ONE_PROJECT = re.compile(
    rf"(?i:(?:(?:could|can|would) you )?(?:please )?use (?:project )?)(?P<key>{KEY})"
    r"(?i: for both(?: steps)?)[.!?]?"
    rf"|(?i:(?:put|keep) both(?: steps)? in (?:project )?)(?P<both>{KEY})[.!]?"
)


# Match the project part of render_search, including its optional assignee and date filters.
_SEARCH_PROJECT = re.compile(
    rf"\b(?P<prefix>[Tt]ickets in )(?P<key>{KEY})"
    r"(?=$| assigned to | with no assignee|, (?:with|created|updated|finished) )"
)


def _creates_ticket(row: UnderstoodRow) -> bool:
    return row.kind == "do" and (
        row.text == JIRA_TICKET or row.text.startswith("Create one ticket")
    )


def _ticket_search_project(plan: CurrentPlan) -> str | None:
    """A single confirmed search on a card that explicitly creates a ticket."""
    rows = {r.kind: r for r in plan.rows if r.state == "understood"}
    if plan.partial or len(plan.rows) != 4 or not {"look_for", "do"} <= rows.keys():
        return None
    if not _creates_ticket(rows["do"]):
        return None
    search = rows["look_for"].text
    if len(re.findall(r"\btickets in ", search, re.I)) != 1:
        return None
    match = _SEARCH_PROJECT.search(search)
    return match["key"] if match else None


def different_projects(plan: CurrentPlan) -> tuple[str, str] | None:
    """An agent can only read and write in one project. Never guess which key to keep."""
    source = _ticket_search_project(plan)
    if not source:
        return None
    places = [r.text for r in plan.rows if r.kind == "where" and r.state == "understood"]
    if len(places) != 1 or not (target := re.fullmatch(rf"Jira project ({KEY})", places[0])):
        return None
    return (source, target[1]) if source != target[1] else None


def _replace_project(task: str, old: str, key: str) -> str | None:
    """Only replace an unambiguous project mention outside a title or ticket number."""
    mentions = [m for m in PROJECT_IN.finditer(task) if m["key"] == old]
    if len(mentions) != 1:
        return None
    start, end = mentions[0].span("key")
    title = title_in(task, clauses_of(task))
    if task[end:].startswith("-") or (title and title.span[0] <= start < title.span[1]):
        return None
    whole = task[:start] + key + task[end:]
    return whole if len(whole) <= COMPOSED_LIMIT else None


def project_word(key: str) -> bool:
    """Exclude conversational answers and parts of a schedule from candidate Jira keys."""
    return not DAY.search(key) and key not in {"AM", "PM", "WHY", "YES", "NO", "OK", "STOP"}


def _for_both(
    plan: CurrentPlan, pair: tuple[str, str], words: str, request: AnswerRequest
) -> Composed | None:
    """Change only the conflicting key, in its own field. Never replace names or limits."""
    before = request.previous
    if match := _ONE_PROJECT.fullmatch(words):
        key = match["key"] or match["both"]
    elif before and before.kind == "reply" and (before.answer or "").endswith(BOTH_STEPS):
        key = words.rstrip(".!")
    else:
        return None
    if key not in pair or not request.changes_workflows:
        return None
    change_source = key == pair[1]
    old = pair[0] if change_source else pair[1]
    if _projects_named(plan.request) != set(pair):
        return None
    whole = _replace_project(plan.request, old, key)
    if whole is None:
        return None
    kind = "look_for" if change_source else "where"
    row = next(r for r in plan.rows if r.kind == kind)
    text = (
        _SEARCH_PROJECT.sub(rf"\g<prefix>{key}", row.text, count=1)
        if change_source
        else f"Jira project {key}"
    )
    updated = row.model_copy(update={"text": text, "note": f"You chose {key} for both steps."})
    return Composed(whole, ("project" if change_source else "destination",), (updated,))


def delivery_blocked(plan: CurrentPlan) -> bool:
    return any(
        rule.kind == "never" and rule.place is None
        for rule in constraints_in(plan.request, clauses_of(plan.request))
    )


def _asks_for_ticket(task: str) -> bool:
    """A ticket named in a title or a negative instruction isn't a destination."""
    if not CREATE_PHRASE.search(task):
        return False
    clauses = clauses_of(task)
    apart = [rule.span for rule in constraints_in(task, clauses)]
    if title := title_in(task, clauses):
        apart.append(title.span)
    return any(not _inside(m.span(), apart) for m in CREATE_PHRASE.finditer(task))


def summary_pending(plan: CurrentPlan) -> bool:
    """A single ticket summary still needs a destination. Reading issues in a project does
    not mean the person wants to create a new ticket there."""
    rows = {row.kind: row for row in plan.rows}
    return (
        not plan.partial
        and len(rows) == len(plan.rows) == 4
        and rows["look_for"].state in ("understood", "changed")
        and "tickets" in rows["look_for"].text.casefold()
        and rows["do"].state == "understood"
        and rows["do"].text == "Sum them up"
        and rows["where"].state == "missing"
        and not _asks_for_ticket(plan.request)
    )


def project_without_ticket(words: str) -> bool:
    """A project on its own could be a source or a destination."""
    if SAME_PROJECT.fullmatch(words.rstrip(".!")):
        return True
    proposal = change_of(words)
    return proposal is not None and proposal.fields in (("project",), ("destination",))


_READ_FROM = re.compile(
    r"(?i:(?:please )?(?:read from|search in|look for (?:issues|tickets) in) "
    rf"(?:jira )?(?:project )?)(?P<key>{KEY})(?i: instead)?[.!]?"
)


def _summary_source(plan: CurrentPlan, words: str) -> Composed | None:
    """Add or replace one verified search project. Keep the name, schedule,
    restrictions and the missing destination as they were."""
    match = _READ_FROM.fullmatch(words)
    if not match or not project_word(key := match["key"]):
        return None
    source = next(row for row in plan.rows if row.kind == "look_for")
    if old := source_project(plan):
        if not source.text.endswith(f"tickets in {old}"):
            return None
        whole = _replace_project(plan.request, old, key)
        if whole is None:
            return None
        text = source.text.removesuffix(old) + key
    else:
        # The Home suggestions name a filter without a project. Confirm the filter
        # against the row before adding a project to that sentence alone.
        subject, stop, rest = plan.request.partition(".")
        if not subject.startswith("Summarise ") or _projects_named(plan.request):
            return None
        search = search_reply(subject.removeprefix("Summarise "))
        if not search or search.project or render_search(search, subject).row.text != source.text:
            return None
        whole = f"{subject} in {key}{stop}{rest}"
        if len(whole) > COMPOSED_LIMIT:
            return None
        text = f"{source.text} in {key}"
    updated = source.model_copy(update={"text": text, "note": f"You chose {key} to read from."})
    return Composed(whole, ("look_for",), (updated,))


def _summary_ticket(plan: CurrentPlan, words: str) -> Composed | None:
    """Only an explicit new ticket adds this step to a plan. Its search stays unchanged."""
    if words.casefold().startswith(("could you ", "can you ", "would you ")):
        words = words.removesuffix("?")
    match = _SUMMARY_TICKET.fullmatch(words)
    if not match or not plan.ask_before_writes:
        return None
    if delivery_blocked(plan):
        return None
    named = match["key"]
    key = source_project(plan) if named.casefold() == "same project" else named
    if key is None or not project_word(key):
        return None
    said = f"Put the summary in one new Jira ticket in {key}"
    whole = _with_sentence(plan.request, said)
    if len(whole) > COMPOSED_LIMIT:
        return None
    step = render_ticket(TicketRead(creates=True, says="summary", said=said), whole).row
    place = render_place(PlaceRead(project=key, said=f"in {key}"), whole).row
    if step.state != "understood" or place.state != "understood":
        return None
    return Composed(whole, ("destination",), (step, place))


def source_project(plan: CurrentPlan) -> str | None:
    """One project named both in the task and in the confirmed Jira search."""
    if plan.partial:
        return None
    sources = [r for r in plan.rows if r.kind == "look_for" and r.state == "understood"]
    named = _projects_named(plan.request)
    if len(named) != 1 or len(sources) != 1:
        return None
    key = next(iter(named))
    if any(_creates_ticket(row) for row in plan.rows):
        return key if _ticket_search_project(plan) == key else None
    if "jira" not in plan.request.casefold() and not summary_pending(plan):
        return None
    return key if re.search(rf"\b{key}\b", sources[0].text) else None


def _missing_destination(plan: CurrentPlan, words: str) -> Composed | None:
    """Answer the card's missing destination without rewriting the project it reads."""
    if plan.partial or ("jira" not in plan.request.casefold() and not source_project(plan)):
        return None
    destinations = [row for row in plan.rows if row.kind == "where"]
    if len(destinations) != 1 or destinations[0].state != "missing":
        return None
    said = words.rstrip(".!")
    if SAME_PROJECT.fullmatch(said):
        if not (key := source_project(plan)):
            return None
    elif match := PROJECT_CHANGE.fullmatch(said) or DESTINATION_CHANGE.fullmatch(said):
        key = match["key"]
        if DAY.search(said) or not project_word(key):
            return None
    else:
        return None
    whole = _with_destination(plan.request, key)
    if whole is None or len(whole) > COMPOSED_LIMIT:
        return None
    row = render_place(PlaceRead(project=key, said=f"in {key}"), whole).row
    if row.state != "understood":
        return None
    return Composed(whole, ("destination",), (row,))


def _projects_named(task: str) -> set[str]:
    """The Jira projects the task names, as "in KAN". A ticket's own key, as KAN-12, is none."""
    return {m.group("key") for m in PROJECT_IN.finditer(task) if task[m.end("key") :][:1] != "-"}


def _with_destination(task: str, key: str) -> str | None:
    """The task with the project its new ticket goes in made `key`, and the project it looks in
    as it was. None when the task makes no ticket or two, or when it names a project away from
    its ticket and another besides, so code can't tell which one the ticket goes in."""
    tickets = list(CREATE_PHRASE.finditer(task))
    if len(tickets) != 1:
        return None
    (ticket,) = tickets
    inside = list(KEY_INSIDE.finditer(ticket.group(0)))
    if len(inside) > 1:
        return None
    if inside:
        start, end = ticket.start() + inside[0].start(), ticket.start() + inside[0].end()
        return task[:start] + key + task[end:]
    after = PLACED_AFTER.match(task, ticket.end())
    if after is not None:
        return task[: after.start("key")] + key + task[after.end("key") :]
    if len(_projects_named(task)) > 1:
        return None
    return f"{task[: ticket.end()]} in {key}{task[ticket.end() :]}"


def _apart_from_the_search(task: str) -> list[tuple[int, int]]:
    """Where the task's words are not its search: its words for the new ticket, each constraint
    it states, and its title."""
    apart = [m.span() for m in CREATE_PHRASE.finditer(task)]
    apart += [c.span for c in constraints_in(task, clauses_of(task))]
    titled = title_in(task, [(m.start(), m.end()) for m in re.finditer(r"[^.!?]+", task)])
    if titled is not None:
        apart.append(titled.span)
    return apart


def _inside(span: tuple[int, int], apart: list[tuple[int, int]]) -> bool:
    return any(a < span[1] and span[0] < b for a, b in apart)


def _with_search(task: str, search: _Search) -> str | None:
    """The task with what its search looks for changed: the status before its tickets replaced
    or added, its kinds of ticket replaced, and how long since an update replaced or added after
    them. None when code can't find the one place where the task says what it looks for, or when
    the task says the same thing somewhere else too, so a change could leave the two at odds."""
    apart = _apart_from_the_search(task)
    nouns = [m for m in SEARCH_NOUN.finditer(task) if not _inside(m.span(), apart)]
    if len(nouns) != 1:
        return None
    (noun,) = nouns
    edits: list[tuple[int, int, str]] = []
    if search.status is not None:
        where = noun.span("status")
        if any(
            m.span() != where and not _inside(m.span(), apart) for m in STATUS_IN.finditer(task)
        ):
            return None
    if search.status is not None or search.noun is not None:
        status = search.status if search.status is not None else noun.group("status")
        kinds = search.noun if search.noun is not None else noun.group("noun")
        edits.append((*noun.span(), " ".join(_lowered(w) for w in (status, kinds) if w)))
    if search.age is not None:
        ages = [m.span() for m in AGE_IN.finditer(task)]
        if len(ages) > 1:
            return None
        if any(not _inside(m.span(), apart + ages) for m in UPDATE_IN.finditer(task)):
            return None
        age = _lowered(search.age)
        # "no updates in 10 days" reads as "with no updates in 10 days" after the tickets.
        age = f"with {age}" if re.match(r"no\s", age, re.IGNORECASE) else age
        edits.append((*ages[0], age) if ages else (noun.end(), noun.end(), f" {age}"))
    for a, b, words in sorted(edits, reverse=True):
        said = _capitalised(words) if _starts_a_sentence(task, a) else words
        task = task[:a] + said + task[b:]
    return task


def _lowered(words: str) -> str:
    """The words as they read inside a sentence: "Closed" is "closed", and "OPS" stays."""
    return words[:1].lower() + words[1:] if words[1:2].islower() else words


def _with_title(task: str, said: str) -> str:
    clauses = [(m.start(), m.end()) for m in re.finditer(r"[^.!?]+", task)]
    old = title_in(task, clauses)
    if old is None:
        return _with_sentence(task, said)
    return task[: old.span[0]] + _capitalised(said) + task[old.span[1] :]


def _with_sentence(task: str, said: str) -> str:
    task = task.rstrip()
    if task and task[-1] not in ".!?":
        task += "."
    sentence = _capitalised(said.strip())
    if sentence[-1:] not in (".", "!", "?"):
        sentence += "."
    return f"{task} {sentence}".strip()


def _capitalised(words: str) -> str:
    return words[:1].upper() + words[1:]


def _tidied(text: str) -> str:
    """The request with the spaces and marks an edit left doubled made single. Its words stay
    as they were."""
    text = " ".join(text.split())
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"[,;:]\s*([,.;:!?])", r"\1", text)
    return re.sub(r"^[\s,.;:]+", "", text).strip()
