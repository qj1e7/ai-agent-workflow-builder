"""The composed request (ADR 0083, decisions 3 and 5), behind `PLANNER_TASK_STATE`.

A follow-up after a set-up card, or after the Planner's own clarifying question, often changes
one detail of the task before: "Call it Weekly review.", "No, Mondays. Keep everything else." or
"Make it 10 am instead". Code, never a model, builds the whole request from the task before and
the follow-up. It keeps the task before as it was and replaces only the field phrases the
follow-up changes: the day, the time and the time zone of the schedule, running only by hand,
the title, the Jira project, and the constraints the person states. Each new value is located in
the follow-up's own words. Words that only steer, as "No," or "Keep everything else", add
nothing. Raw earlier messages are never joined into an instruction.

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

from agent_runtime.contract import AnswerRequest, TaskField
from agent_runtime.planner import visible_words
from agent_runtime.reading import BY_HAND, NOT_BY_HAND, schedule_phrases
from agent_runtime.task_state import ASK_FIRST, MANUAL, NEVER, TITLE, ZONE, title_in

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
    r"^(?:(?:no|nope|nah|actually|oh|ok|okay|yes|yeah|yep|sure|sorry|hmm|well|wait|also|and|but|"
    r"then|please|pls|instead|rather|right|great|thanks|thank\s+you|cheers|oops|correction|"
    r"change\s+of\s+plan|on\s+second\s+thought)\b[\s,]*)+",
    re.IGNORECASE,
)
"""Words at the start of a clause that only steer, as "No," or "Actually"."""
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
LEADS_A_CHANGE: Final = re.compile(
    r"^(?:(?:can\s+you\s+|please\s+)?(?:make|change|move|set|switch|put|shift|push|bring)\s+"
    r"(?:it|that|this|the\s+(?:schedule|time|day))?\s*(?:to|for)?\s*|"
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


@dataclass(frozen=True)
class _When:
    day: str | None = None
    time: str | None = None
    zone: str | None = None


@dataclass
class _Change:
    """What a follow-up changes, each value in its own words."""

    when: _When | None = None
    by_hand: str | None = None
    title: str | None = None
    project: str | None = None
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
        if self.constraints:
            named.append("constraint")
        return tuple(named)


@dataclass(frozen=True)
class Composed:
    """The whole request code built, and the fields the follow-up changed."""

    request: str
    changed: tuple[FieldName, ...]


def composed_request(request: AnswerRequest) -> Composed | None:
    """The whole request a follow-up comes to, or None when the follow-up is no change to the
    task before, so it gets today's answer."""
    before = request.previous
    if before is None or before.kind not in FOLLOWS:
        return None
    task = " ".join(visible_words(before.request).split())
    now = " ".join(visible_words(request.task).split())
    if not task or QUESTION.search(now):
        return None
    if before.kind in NEEDS_A_TASK_BEFORE and QUESTION.search(task):
        return None
    change = change_of(now)
    if change is None or not change.fields or change_of(task) is not None:
        # Nothing changes, or the request before is itself only a change, with no task in it,
        # as when the Portal sent the follow-up before rather than the request it composed.
        return None
    whole = _applied(task, change)
    if whole is None or len(whole) > COMPOSED_LIMIT:
        return None
    return Composed(whole, change.fields)


def change_of(words: str) -> _Change | None:
    """What the words change, when every clause of them is a field phrase or only steers, or
    None when any clause is anything else."""
    change = _Change()
    for raw in CLAUSE_SPLIT.split(words):
        clause = TRAILS.sub("", STEERS.sub("", raw.strip())).strip()
        if not clause or KEEPS_THE_REST.match(clause):
            continue
        if not _took(clause, change):
            return None
    return change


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
    return said if said.casefold().startswith("at ") else f"at {said}"


# Building the whole request from the task before.


def _applied(task: str, change: _Change) -> str | None:
    whole = task
    if change.when is not None:
        whole = _with_when(whole, change.when)
        if whole is None:
            return None
    if change.by_hand is not None:
        whole = _with_by_hand(whole, change.by_hand)
    if change.project is not None:
        whole = _with_project(whole, change.project)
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
    for a, b, words in sorted(edits, key=lambda e: e[0], reverse=True):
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


def _with_by_hand(task: str, said: str) -> str:
    stretch = _schedule_stretch(task)
    if isinstance(stretch, tuple):
        start, end = stretch
        rest = re.sub(r"^[\s,;:]+", "", task[end:])
        if _starts_a_sentence(task, start):
            rest = _capitalised(rest)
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
