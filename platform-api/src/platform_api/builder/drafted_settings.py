"""The settings of a drafted workflow, and the questions that fill them (ADR 0051, section 5).

Code, never a model, marks each setting, writes each question and reads each answer. A setting
is filled when code found it in the person's words or the person chose or typed it, guessed when
the drafter picked it and the person can change it, and needed while nobody has given it. The
drafter writes the plan's settings. The builder adds the ones it never writes: who says yes on each
run to a write through our blocks, the write key each of n8n's own blocks that writes needs, above
how many records an Ask an Approver step asks (`step_numbers`), and where each Tell posts
(`tell_places`).

Five kinds are never guessed: the run time, the Jira project, a channel or an address a notice
posts to, the Approvers and a write key. A place the class file names as where a notice posts,
written out in the plan, becomes a setting too, so nothing there stands as a guess. A team default
is the one exception: it fills a Jira project or the Approvers as a guess the card shows, never a
run time (DG14).

Pure."""

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any, Final, Literal, cast

from platform_api.builder.ask_words import USE_A_WHOLE_NUMBER, typed_number
from platform_api.builder.versions import SCHEDULE_TYPE, schedule_words
from platform_api.orchestration import (
    NODE_CLASSES,
    STEP_APPROVERS,
    TYPE_OF,
    Day,
    DrafterFacts,
    Off,
    OnType,
    PlanBlock,
    PlanSetting,
    Runs,
    SettingKind,
    SettingMark,
    SettingPlace,
    WorkflowPlan,
    number_of,
    records_words,
)
from platform_api.shared import UserId

type Kind = SettingKind | Literal["approvers", "key", "ask_above", "tell"]
type How = Literal["words", "chose", "typed", "n8n", "default", "link"]
type Mark = SettingMark

APPROVERS: Final = "approvers"
ANY_APPROVER: Final = "Any Approver on the team"
"""A use case can't name its Approvers until ADR 0024's names are built, so any Approver who
isn't a party decides. Each Ask an Approver step keeps the count the plan gives it."""
TWO_APPROVERS: Final = "2 Approvers, one after the other"
"""Each Ask an Approver step asks two different Approvers, one after the other (DG-ASK). Offered
only to a plan with a step to count (DG15)."""
APPROVER_COUNTS: Final[Mapping[str, int]] = {ANY_APPROVER: 1, TWO_APPROVERS: 2}
KEY_PREFIX: Final = "key:"
ASK_ABOVE_PREFIX: Final = "ask_above:"
"""An Ask an Approver step's number of records, by the step's name (ADR 0070, section 5)."""
TELL_PREFIX: Final = "tell:"
"""Where a Tell posts, by the Tell's name."""
type TellPlace = Literal["channel", "email", "both"]
TELL_WORDS: Final[Mapping[TellPlace, str]] = {
    "channel": "The team’s Teams channel",
    "email": "The team’s email list",
    "both": "Teams and the email list",
}
"""Each place our Tell posts to, as the card says it. The platform's settings fix the channel and
the list, so a person picks only which."""
NO_EMAILS: Final = (
    "Teams is the only place it can post until an Admin adds the team’s emails to Tell posts, "
    "under Teams posts in Settings."
)
NO_FLOW: Final = (
    "Teams is the only place it can post until an Admin connects Tell posts to a flow and adds "
    "the team’s emails there, under Teams posts in Settings."
)
EVERY_TIME_VALUE: Final = "every_time"
EVERY_TIME_SAID: Final = "Every time"
ONLY_ABOVE: Final = "Only above"
ANOTHER_NUMBER: Final = "Another number"
"""The button that opens a box to type the number in, beside the ones to pick."""
PLACEHOLDER: Final = re.compile(r"<<([a-z][a-z0-9_]{0,39})>>")
CHOOSERS: Final = frozenset({"select"})
"""Target parameters that only pick which other one applies, as Slack's select picks a channel or
a user."""
TEXT_LIMIT: Final = 200

DAY_CHOICES: Final[tuple[tuple[Day, str], ...]] = (
    ("every_day", "Every day"),
    ("weekdays", "Weekdays"),
    ("monday", "Mondays"),
    ("friday", "Fridays"),
)
TIME_CHOICES: Final = ("08:00", "09:00", "13:00", "17:00")
DAYS_SAID: Final[Mapping[str, str]] = {
    "every_day": "Every day",
    "weekdays": "Weekdays",
    "monday": "Mondays",
    "tuesday": "Tuesdays",
    "wednesday": "Wednesdays",
    "thursday": "Thursdays",
    "friday": "Fridays",
    "saturday": "Saturdays",
    "sunday": "Sundays",
}
ORDER: Final[Mapping[Kind, int]] = {
    "run_time": 0,
    "jira_project": 1,
    "channel": 1,
    "address": 1,
    "repository": 1,
    "confluence_page": 1,
    "text": 2,
    "key": 3,
    "approvers": 4,
    "ask_above": 5,
    "tell": 1,
}
"""What the workflow can't start without first, then where it reads, writes and posts, then the
keys, then the Approvers, then above how many records a step asks."""
TYPE_A_TIME: Final = "Type a time"
TYPE_ONE: Final = "Type one"
KEYS_LATER: Final = "It needs a write key. Write keys come in a later step."
NO_CHANNEL: Final = (
    "The platform’s Slack key can’t see any channel yet, so there is nothing to pick. An "
    "Admin can check the Slack connection in Settings."
)
UNREAD: Final[Mapping[Kind, str]] = {
    "run_time": "I couldn’t read a time in that. Try 7:45 or 6pm.",
    "jira_project": "That isn’t one of the team’s Jira projects.",
    "channel": "That isn’t a Slack channel the platform’s key can see.",
    "address": "That isn’t an email address.",
    "repository": "Write the repository as owner/name, like langchain-ai/langgraph.",
    "confluence_page": "That isn’t one of the team’s Confluence pages.",
    "text": "Type a few words.",
    "approvers": "Pick one of the choices.",
    "key": KEYS_LATER,
    "ask_above": USE_A_WHOLE_NUMBER,
    "tell": "Pick one of the choices.",
}
NOT_A_CHOICE: Final = "Pick one of the choices."
PICK_THE_DAY: Final = "Pick how often it runs first."
_TIME: Final = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*$", re.IGNORECASE)
_RUN_TIME: Final = re.compile(r"^([a-z_]+) (\d{2}):(\d{2})$")
_REPOSITORY: Final = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
PAGE_ID: Final = re.compile(r"\d{1,20}")
"""A Confluence page outside the team's list is read by its id (DG13)."""
_EMAIL: Final = re.compile(r"^[^@\s,;<>\"']{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


@dataclass(frozen=True)
class Source:
    """Where a filled value came from, and who gave it."""

    value: str
    how: How
    by: UserId | None
    name: str | None = None
    """The system's own name for a value a pasted link gave, as a Confluence page's title."""
    offers: tuple[int, ...] = ()
    """For a step that asks every time until the person says above how many records: the numbers
    they may have meant, which its question offers."""


type Sources = Mapping[str, Source]


@dataclass(frozen=True)
class SettingNow:
    id: str
    kind: Kind
    label: str
    value: str | None
    """A run time is code's reading, as "monday 09:00". A run time still needed may hold only the
    day the words named. None while needed otherwise."""
    mark: Mark
    source: Source | None
    """How a filled value was given."""
    block: str | None = None
    """For the Approvers, a key and a step's number: the block it is for, shown in quotes."""
    writes: bool = False
    """It fills where Propose a change writes, which takes only the team's own Jira projects."""
    asks: bool = False
    """For the Approvers: the plan has an Ask an Approver step, so two Approvers can be asked."""
    numbered: bool = False
    """For the Approvers: a step there has a number of records, so it may not ask on each run
    (ADR 0070, section 5). The safety check's report says when it asks."""
    always_asks: str | None = None
    """For a step's number: why the step asks every time and takes none, as code can't trust a
    count there."""
    offers: tuple[int, ...] = ()
    """For a step's number still needed: the numbers its question offers."""
    blocks: tuple[str, ...] = ()
    """For a plan's setting: the blocks it fills."""
    cant_run: str | None = None
    """For a plan's setting: a block it fills that can't run on this platform, when each one does,
    so the setting isn't asked (`held_where_it_cant_run`)."""
    places: tuple[TellPlace, ...] = ()
    """For where a Tell posts: the places the team's Tell flow posts to now, which its question
    offers."""
    tell_flow: bool = False
    """For where a Tell posts: Tell posts has a flow, so only the team's emails are missing for
    email."""


@dataclass(frozen=True)
class Choice:
    value: str
    label: str


@dataclass(frozen=True)
class Asking:
    key: str
    """The short words before the question, as When or Jira."""
    words: str
    choices: tuple[Choice, ...]
    typed: str | None
    """The words on the button that opens a box to type in, or None when typing isn't read."""
    waits: str | None
    """Why it can't be answered now. It then has no choices."""


@dataclass(frozen=True)
class Answered:
    value: str
    filled: bool
    """False for a run time that has its day but still needs its time."""


@dataclass(frozen=True)
class Unread:
    words: str


def key_id(block: str) -> str:
    return f"{KEY_PREFIX}{block}"


def settings_of(plan: WorkflowPlan, sources: Sources) -> tuple[SettingNow, ...]:
    """Every setting of the revision: the plan's, then a write key for each of n8n's own blocks
    that writes, then who says yes on each run to the writes through our blocks."""
    proposes = {b.name for b in plan.blocks if b.type == TYPE_OF["propose"]}
    settings = [
        _from_plan(s, sources.get(s.id), any(f.block in proposes for f in s.fills))
        for s in plan.settings
    ]
    for block in plan.blocks:
        if _writes_with_a_key(block.type, block.version, block.parameters):
            settings.append(
                SettingNow(
                    key_id(block.name), "key", "Write key for", None, "needed", None, block.name
                )
            )
    writes = [b.name for b in plan.blocks if b.type == TYPE_OF["write"]]
    steps = [b for b in plan.blocks if b.type == TYPE_OF["ask"]]
    asks = bool(steps)
    numbered = any(number_of(step.parameters) is not None for step in steps)
    given = sources.get(APPROVERS)
    filled = given is not None and given.value in APPROVER_COUNTS
    filled = filled and (asks or given is not None and given.value == ANY_APPROVER)
    if writes or (asks and filled):
        defaulted = given is not None and given.how == "default"
        mark: Mark = "needed" if not filled else "guessed" if defaulted else "filled"
        settings.append(
            SettingNow(
                APPROVERS,
                "approvers",
                "Who approves" if numbered else "Who approves on each run",
                given.value if filled and given is not None else None,
                mark,
                given if filled else None,
                writes[0] if len(writes) == 1 else None,
                asks=asks,
                numbered=numbered,
            )
        )
    return tuple(settings)


def counted(plan: WorkflowPlan, sources: Sources) -> WorkflowPlan:
    """The plan as it is laid out: with the Approvers set to two, one after the other, each Ask an
    Approver step asks two. A step is never laid out with fewer than the plan gives it, so one
    the drafter set to two keeps two whatever the Approvers say."""
    given = sources.get(APPROVERS)
    if given is None or given.value != TWO_APPROVERS:
        return plan
    blocks = [
        b.model_copy(update={"parameters": {**b.parameters, STEP_APPROVERS: 2}})
        if b.type == TYPE_OF["ask"]
        else b
        for b in plan.blocks
    ]
    return plan.model_copy(update={"blocks": blocks})


def as_read_back(plan: WorkflowPlan, sources: Sources) -> Sources:
    """The sources of a plan read back from n8n: two Approvers is dropped when a step there asks
    fewer, as a person who lowered it left it, so their change stands and the card asks again."""
    if counted(plan, sources) == plan:
        return sources
    return {k: v for k, v in sources.items() if k != APPROVERS}


RUN_TIME_LABEL: Final = "Run time"


def _from_plan(setting: PlanSetting, given: Source | None, writes: bool) -> SettingNow:
    value, mark = setting.value, setting.mark
    blocks = tuple(dict.fromkeys(f.block for f in setting.fills))
    if setting.kind == "run_time":
        # Code names it: the drafter's own label has been a block's name, "Every Monday at 9am".
        setting = setting.model_copy(update={"label": RUN_TIME_LABEL})
    if setting.kind == "run_time":
        reading = run_time_of(value)
        if reading is None:
            day = value if value in DAYS_SAID else None
            value, mark = day, "needed"
    if mark == "guessed" and given is not None and given.how == "default" and given.value == value:
        return SettingNow(
            setting.id,
            setting.kind,
            setting.label,
            value,
            mark,
            given,
            writes=writes,
            blocks=blocks,
        )
    if mark != "filled" or value is None:
        return SettingNow(
            setting.id, setting.kind, setting.label, value, mark, None, writes=writes, blocks=blocks
        )
    source = given if given is not None and given.value == value else Source(value, "words", None)
    return SettingNow(
        setting.id,
        setting.kind,
        setting.label,
        value,
        "filled",
        source,
        writes=writes,
        blocks=blocks,
    )


def held_where_it_cant_run(
    settings: Sequence[SettingNow], cant_run: Collection[str]
) -> tuple[SettingNow, ...]:
    """The settings, with each that fills only blocks that can't run on this platform, as the
    check stops them and nobody can clear it in the app, held: it waits, so no answer is asked
    for a block that would never run (walk 18 Dec, polish 9)."""
    return tuple(
        replace(s, cant_run=s.blocks[0]) if s.blocks and all(b in cant_run for b in s.blocks) else s
        for s in settings
    )


def run_time_of(value: str | None) -> tuple[Day, str] | None:
    """Code's reading of a run time, "monday 09:00", as its day and time. None for anything
    else, such as the person's own words for one code couldn't read."""
    found = _RUN_TIME.match(value or "")
    if found is None or found.group(1) not in DAYS_SAID:
        return None
    hour, minute = int(found.group(2)), int(found.group(3))
    if hour > 23 or minute > 59:
        return None
    return cast(Day, found.group(1)), f"{hour:02d}:{minute:02d}"


def shown(setting: SettingNow) -> str | None:
    """The value as a person reads it: a run time as "every Monday at 9:00"."""
    if setting.value is None or setting.mark == "needed":
        return None
    if setting.kind == "run_time":
        reading = run_time_of(setting.value)
        return setting.value if reading is None else schedule_words(*reading)
    if setting.kind == "ask_above":
        return ask_above_words(setting.value)
    if setting.kind == "tell":
        return TELL_WORDS.get(cast(TellPlace, setting.value), setting.value)
    return setting.value


def ask_above_words(value: str) -> str:
    if value == EVERY_TIME_VALUE:
        return EVERY_TIME_SAID
    return f"{ONLY_ABOVE} {records_words(int(value))}"


def next_question(settings: Sequence[SettingNow], facts: DrafterFacts) -> SettingNow | None:
    """The one question the card asks now: the first setting still needed, in the ADR's order,
    that can be answered now."""
    asked = [
        (ORDER[s.kind], index, s)
        for index, s in enumerate(settings)
        if s.mark == "needed" and asking(s, facts).waits is None
    ]
    return min(asked, key=lambda found: found[:2])[2] if asked else None


def asking(setting: SettingNow, facts: DrafterFacts, listed_at: str | None = None) -> Asking:
    """The question for one setting, in code's fixed words for its kind, with 2 to 4 choices from
    the platform's own data where there are any. A guessed setting's Change offers the same.
    `listed_at` is when Slack last listed its channels, once it stopped answering. A setting held
    for a block that can't run waits, with no choices."""
    question = _asking(setting, facts, listed_at)
    if setting.cant_run is None:
        return question
    waits = f"“{setting.cant_run}” can’t run on this platform, so it isn’t asked."
    return replace(question, choices=(), typed=None, waits=waits)


def _asking(setting: SettingNow, facts: DrafterFacts, listed_at: str | None) -> Asking:
    match setting.kind:
        case "run_time":
            day = setting.value if setting.value in DAYS_SAID else None
            if day is None:
                choices = tuple(Choice(d, said) for d, said in DAY_CHOICES)
                return Asking("When", "How often should it run?", choices, None, None)
            times = tuple(Choice(t, _clock(t)) for t in TIME_CHOICES)
            return Asking("When", f"{DAYS_SAID[day]}, at what time?", times, TYPE_A_TIME, None)
        case "jira_project":
            known = facts.jira_writes if setting.writes else facts.jira_projects
            return _pick("Jira", "Which Jira project should it use?", known, False, facts.names)
        case "channel":
            if not facts.channels:
                return Asking(
                    "Slack", "Which Slack channel should it post in?", (), None, NO_CHANNEL
                )
            words = "Which Slack channel should it post in?"
            if listed_at is not None:
                words += (
                    " Slack didn’t answer just now, so these are the channels it listed at "
                    f"{listed_at}."
                )
            return _pick("Slack", words, facts.channels, False)
        case "repository":
            return _pick(
                "GitHub", "Which GitHub repository should it read?", facts.repositories, True
            )
        case "confluence_page":
            words = "Which Confluence page should it read?"
            return _pick("Confluence", words, facts.confluence_pages, False, facts.names, False)
        case "address":
            return Asking("To", "Which email address should it send to?", (), TYPE_ONE, None)
        case "text":
            return Asking("Words", f"What should “{setting.label}” be?", (), TYPE_ONE, None)
        case "approvers":
            about = "its writes" if setting.block is None else f"“{setting.block}”"
            words = f"Who approves {about}{'' if setting.numbered else ' on each run'}?"
            counts = (ANY_APPROVER, TWO_APPROVERS) if setting.asks else (ANY_APPROVER,)
            return Asking("Approval from", words, tuple(Choice(c, c) for c in counts), None, None)
        case "key":
            return Asking(
                "Key", f"Which write key should “{setting.block}” use?", (), None, KEYS_LATER
            )
        case "ask_above":
            words = f"When should “{setting.block}” ask?"
            if setting.always_asks is not None:
                return Asking("Approval step", words, (), None, setting.always_asks)
            every = Choice(EVERY_TIME_VALUE, EVERY_TIME_SAID)
            offered = (Choice(str(n), ask_above_words(str(n))) for n in setting.offers)
            return Asking("Approval step", words, (every, *offered), ANOTHER_NUMBER, None)
        case "tell":
            words = f"Where should “{setting.block}” post?"
            if all(place == setting.value for place in setting.places):
                missing = NO_EMAILS if setting.tell_flow else NO_FLOW
                return Asking("Posts to", words, (), None, missing)
            choices = tuple(Choice(p, TELL_WORDS[p]) for p in setting.places)
            return Asking("Posts to", words, choices, None, None)


def _pick(
    key: str,
    words: str,
    known: Sequence[str],
    typed_too: bool,
    names: Mapping[str, str] | None = None,
    with_value: bool = True,
) -> Asking:
    """Up to four of what the system's key reaches, each with the system's own name for it, as
    "OPS, Operations", and a box to type in when there are more, or when any value of the right
    shape may do."""
    named = names or {}
    choices = tuple(Choice(v, _named(v, named.get(v), with_value)) for v in known[:4])
    typed = TYPE_ONE if typed_too or len(known) > len(choices) else None
    if not choices and typed is None:
        return Asking(key, words, (), None, NONE_TO_PICK)
    return Asking(key, words, choices, typed, None)


NONE_TO_PICK: Final = "The team has none to pick from yet, so it waits."


def _named(value: str, name: str | None, with_value: bool) -> str:
    """A Jira project reads "OPS, Operations". A page's id means nothing to a person, so it
    reads as its title alone."""
    if not name or name == value:
        return value
    return f"{value}, {name}" if with_value else name


def _clock(at: str) -> str:
    hour, minute = at.split(":")
    return f"{int(hour)}:{minute}"


def read_answer(
    setting: SettingNow, facts: DrafterFacts, *, choice: str | None, typed: str | None
) -> Answered | Unread:
    """What a tapped choice or typed words give the setting. A choice must be one the question
    offers. Typed words are read by code, and words it reads nothing in come back unread."""
    question = asking(setting, facts)
    if question.waits is not None:
        return Unread(question.waits)
    if choice is not None:
        if choice not in {c.value for c in question.choices}:
            return Unread(NOT_A_CHOICE)
        return _given(setting, choice)
    if typed is None or question.typed is None:
        return Unread(NOT_A_CHOICE)
    read = typed_time(typed) if setting.kind == "run_time" else passes(setting.kind, typed, facts)
    if read is not None and setting.kind == "jira_project" and _ours_only(setting, facts, read):
        return Unread(NOT_OURS)
    return Unread(UNREAD[setting.kind]) if read is None else _given(setting, read)


NOT_OURS: Final = "Propose a change writes only to the team’s own Jira projects. Pick one of them."


def _ours_only(setting: SettingNow, facts: DrafterFacts, project: str) -> bool:
    """A project Propose a change can't write to, for a setting that fills its place."""
    return setting.writes and project not in facts.jira_writes


def _given(setting: SettingNow, value: str) -> Answered:
    if setting.kind != "run_time":
        return Answered(value, True)
    if value in DAYS_SAID:
        return Answered(value, False)
    return Answered(f"{setting.value} {value}", True)


def passes(kind: Kind, typed: str, facts: DrafterFacts) -> str | None:
    """The value, as the platform writes it, when what a person gave passes the check for its
    kind, in the chat or in n8n: a project, a page or a channel the team's data holds, or a value
    of the right shape. None when it doesn't. A run time is read on its own."""
    typed = typed.strip()
    match kind:
        case "run_time":
            return typed if run_time_of(typed) is not None else None
        case "jira_project":
            return _one_of(facts.jira_projects, typed)
        case "channel":
            return _one_of(facts.channels, typed if typed.startswith("#") else f"#{typed}")
        case "confluence_page":
            listed = _one_of(facts.confluence_pages, typed)
            return listed or (typed if PAGE_ID.fullmatch(typed) else None)
        case "repository":
            return typed if _REPOSITORY.fullmatch(typed) else None
        case "address":
            return typed if _EMAIL.fullmatch(typed) else None
        case "text":
            return typed if 0 < len(typed) <= TEXT_LIMIT and typed.isprintable() else None
        case "ask_above":
            number = typed_number(typed)
            return None if number is None else str(number)
        case "approvers" | "key" | "tell":
            return None


def _one_of(known: Sequence[str], typed: str) -> str | None:
    return next((k for k in known if k.casefold() == typed.casefold()), None)


def typed_time(typed: str) -> str | None:
    """A time typed as 7:45, 18:30 or 6pm, as "07:45". A bare hour, as 9, might be morning or
    evening, so it reads as nothing: a time is never guessed."""
    found = _TIME.match(typed)
    if found is None:
        return None
    hour, minute, half = int(found.group(1)), found.group(2), found.group(3)
    if minute is None and half is None:
        return None
    if half is not None:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.replace(".", "").lower() == "pm" else 0)
    at = int(minute or 0)
    if hour > 23 or at > 59:
        return None
    return f"{hour:02d}:{at:02d}"


_MOVE_TIME: Final = re.compile(
    r"(?:(?:actually|sorry),?\s+)?"
    r"(?:(?:please|could you|can you|would you|let['’]s)\s+)?"
    r"(?:move|set|make|change|shift)\s+(?:it|that|this|the (?:time|schedule))\s+"
    r"(?:(?:to|for|at)\s+)?(?P<time>\d{1,2}(?::\d{2})?\s*(?:am|pm)?)"
    r"(?:\s+instead)?(?:,?\s+please)?[.?!]?",
    re.IGNORECASE,
)


def time_follow_up(plan: WorkflowPlan, words: str) -> tuple[str, str] | None:
    """An explicit clock-only change on a single, filled run time. No guesses or model."""
    match = _MOVE_TIME.fullmatch(words.strip())
    if match is None or (at := typed_time(match["time"])) is None:
        return None
    times = [s for s in plan.settings if s.kind == "run_time"]
    if len(times) != 1 or times[0].mark != "filled":
        return None
    setting = times[0]
    before = run_time_of(setting.value)
    if before is None or before[1] == at:
        return None
    return setting.id, f"{before[0]} {at}"


def with_answer(plan: WorkflowPlan, setting_id: str, value: str, mark: Mark) -> WorkflowPlan:
    """The plan with one of its settings given this value and mark. The Approvers and keys are
    not the plan's, so the plan stays as it is for them."""
    settings = [
        s.model_copy(update={"value": value, "mark": mark}) if s.id == setting_id else s
        for s in plan.settings
    ]
    return plan.model_copy(update={"settings": settings})


def never_guessed(plan: WorkflowPlan) -> WorkflowPlan:
    """The plan with each place a notice of n8n's own posts to, as the class file names it, held
    by a setting. A place the drafter wrote out there becomes a setting still needed, in place of
    a guess. A place an expression picks is left to the checker, which flags it."""
    taken = {s.id for s in plan.settings}
    held = {(f.block, f.parameter) for s in plan.settings for f in s.fills}
    blocks: list[Any] = []
    added: list[PlanSetting] = []
    for block in plan.blocks:
        parameters = deepcopy(block.parameters)
        for path, kind in never_guessed_places(block.type, block.version, parameters):
            value = place_at(parameters, path)
            if not isinstance(value, str) or not value or value.startswith("="):
                continue
            if (block.name, path) in held or PLACEHOLDER.fullmatch(value):
                continue
            setting_id = free_id(kind, taken)
            taken.add(setting_id)
            put_at(parameters, path, f"<<{setting_id}>>")
            added.append(
                PlanSetting(
                    id=setting_id,
                    kind=kind,
                    label="Slack channel" if kind == "channel" else "Address",
                    fills=[SettingPlace(block=block.name, parameter=path)],
                    value=None,
                    mark="needed",
                )
            )
        blocks.append(block.model_copy(update={"parameters": parameters}))
    if not added:
        return plan
    return plan.model_copy(update={"blocks": blocks, "settings": [*plan.settings, *added]})


def placeholders(blocks: Iterable[PlanBlock]) -> list[tuple[str, str, str]]:
    """Every placeholder standing in a block's parameters: the block, the path and the id."""
    found: list[tuple[str, str, str]] = []
    for block in blocks:
        for path, value in _leaves(block.parameters, ""):
            if isinstance(value, str) and (match := PLACEHOLDER.fullmatch(value)) is not None:
                found.append((block.name, path, match.group(1)))
    return found


def strays(plan: WorkflowPlan) -> list[tuple[str, str, str]]:
    """Each placeholder no setting fills where it stands. Whatever made it, a revision with one
    is never sent, since it would run with the placeholder as its value."""
    held = {(s.id, f.block, f.parameter) for s in plan.settings for f in s.fills}
    return [(b, path, i) for b, path, i in placeholders(plan.blocks) if (i, b, path) not in held]


def _leaves(value: Any, path: str) -> list[tuple[str, Any]]:
    """Each value in a block's parameters with its dotted path. A value inside a list has a path
    no setting can fill, so it keeps the list's index in brackets."""
    if isinstance(value, dict):
        return [
            leaf
            for key, inner in cast(dict[str, Any], value).items()
            for leaf in _leaves(inner, f"{path}.{key}" if path else key)
        ]
    if isinstance(value, list):
        return [
            leaf
            for index, inner in enumerate(cast(list[Any], value))
            for leaf in _leaves(inner, f"{path}[{index}]")
        ]
    return [(path, value)]


EMAILS: Final = frozenset(
    {"n8n-nodes-base.gmail", "n8n-nodes-base.microsoftOutlook", "n8n-nodes-base.emailSend"}
)
"""The notices that send email, where each place is an address. Every other notice's place is a
channel, a Slack user included, as the drafter classes them."""
READ_PLACES: Final[Mapping[str, SettingKind]] = {
    "jira_tickets": "jira_project",
    "github_releases": "repository",
    "confluence_page": "confluence_page",
}
"""The kind of setting our Read's place takes, by what it reads, as the drafter classes it."""
PLACE_WORDS: Final[Mapping[SettingKind, str]] = {
    "run_time": "a run time",
    "jira_project": "a Jira project",
    "channel": "a Slack channel",
    "address": "an address",
    "repository": "a repository",
    "confluence_page": "a Confluence page",
    "text": "words",
}


def place_kinds(block: PlanBlock) -> dict[str, SettingKind]:
    """The kind of setting each place in the block takes, by its full path: where a notice of
    n8n's posts, a schedule's rule, and our Read's and Propose a change's place. Any other
    parameter takes no setting a person can move there."""
    kinds = dict(never_guessed_places(block.type, block.version, block.parameters))
    if block.type == SCHEDULE_TYPE:
        kinds["rule"] = "run_time"
    if block.type == "n8n-nodes-base.jira":
        project = block.parameters.get("project")
        kinds["project.value" if isinstance(project, dict) else "project"] = "jira_project"
    if block.type == TYPE_OF["read"]:
        kinds["place"] = READ_PLACES.get(str(block.parameters.get("source")), "text")
    if block.type == TYPE_OF["propose"]:
        action = str(block.parameters.get("action") or "")
        kinds["place"] = "confluence_page" if action.startswith("confluence.") else "jira_project"
    return kinds


def never_guessed_places(
    node_type: str, version: object, parameters: Mapping[str, Any]
) -> list[tuple[str, SettingKind]]:
    """Each parameter where one of n8n's own notices posts, as the class file names it, by its
    full path, with the kind of setting it takes."""
    if node_type.startswith("CUSTOM.") or node_type == SCHEDULE_TYPE:
        return []
    verdict = NODE_CLASSES.verdict(node_type, version, parameters)
    if not isinstance(verdict, Runs) or verdict.on != "notice" or verdict.use is None:
        return []
    places: list[tuple[str, SettingKind]] = []
    for path in verdict.use.target:
        if path in CHOOSERS:
            continue
        value = place_at(parameters, path)
        full = f"{path}.value" if isinstance(value, dict) and "value" in value else path
        kind: SettingKind = "address" if node_type in EMAILS else "channel"
        places.append((full, kind))
    return places


def _writes_with_a_key(node_type: str, version: object, parameters: Mapping[str, Any]) -> bool:
    """One of n8n's own blocks for a system the class file knows, set to do what its class turns
    off: a write, which only a write key could make."""
    if node_type.startswith("CUSTOM."):
        return False
    entry = NODE_CLASSES.entry(node_type)
    if not isinstance(entry, OnType) or not entry.uses:
        return False
    verdict = NODE_CLASSES.verdict(node_type, version, parameters)
    return isinstance(verdict, Off) and verdict.because == "operation"


def free_id(kind: SettingKind, taken: set[str]) -> str:
    number = 1
    while f"{kind}_{number}" in taken:
        number += 1
    return f"{kind}_{number}"


def place_at(parameters: Mapping[str, Any], path: str) -> Any:
    value: Any = parameters
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = cast(Mapping[str, Any], value).get(part)
    return value


def put_at(parameters: dict[str, Any], path: str, value: Any) -> None:
    *parents, last = path.split(".")
    held: dict[str, Any] | None = parameters
    for part in parents:
        inner: object = None if held is None else held.get(part)
        held = cast(dict[str, Any], inner) if isinstance(inner, dict) else None
    if held is not None:
        held[last] = value
