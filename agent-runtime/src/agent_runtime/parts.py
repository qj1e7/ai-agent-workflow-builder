"""Every part of a request, marked (plan 4.1, spec 6.5).

Each clause the person typed comes back with what happened to it: a tick for a clause the answer
does, a cross with its reason for one it doesn't, or the question the answer asks. No clause is
dropped. The marks are read off the answer code already decided and the request, so they never
claim more than the answer holds.
"""

import re
from dataclasses import dataclass
from typing import Final

from agent_runtime.abilities import (
    approval_words,
    change_verbs_in,
    changes_beyond_the_abilities,
    commands_a_change,
    drafter_does,
    orders_only_what_it_can,
    other_systems,
    unread_field_in,
    why_not,
)
from agent_runtime.contract import (
    AbilitiesAnswer,
    CantAnswer,
    CantRow,
    CheckWorkflowsAnswer,
    DidntFollowAnswer,
    EditAnswer,
    ExplainAnswer,
    FreeReplyAnswer,
    NeedsMeAnswer,
    PartAnswer,
    PartMark,
    PartReason,
    PauseAnswer,
    PlannerAnswer,
    PlannerFacts,
    QuestionAnswer,
    RefusedAnswer,
    RemoveSoftwareAnswer,
    RequestPart,
    ResumeAnswer,
    SetupCardAnswer,
    WatchlistAnswer,
    WhichSoftwareAnswer,
    WhyStoppedAnswer,
)
from agent_runtime.edits import (
    QUESTION_START,
    STATE_WORDS,
    asks,
    edit_marks,
    switch_marks,
)
from agent_runtime.planner import NOTE_LIMIT, TEXT_LIMIT, plain, visible_words
from agent_runtime.reading import (
    FILLER,
    KNOWN_WORDS,
    POLITE,
    TaskRead,
    clauses_of,
    days_asked,
    instructs_the_planner,
    names_a_yes,
    negated,
    polite,
    schedule_clashes,
    schedule_unheld,
    trim,
    without_runs_by_itself,
)
from agent_runtime.removals import another, points_back, removal_of
from agent_runtime.task_state import task_state_on
from agent_runtime.watch_words import surely_watches_them

NOT_FOLLOWED: Final = "I didn’t follow this part."
OWN_WORK_NOTE: Final = "You can’t approve your own work."
APPROVAL_SWITCH_NOTE: Final = "Only an Admin can change this in Settings, Approval."
OWN_TIME: Final = (
    "The Software watchlist checks all your software together, on one schedule. I can’t give "
    "one software its own time yet."
)
HOW_OFTEN: Final = "I can’t run things that often yet."
REASON_OF_NOTE: Final[dict[str, PartReason]] = {
    NOT_FOLLOWED: "not_followed",
    OWN_TIME: "own_time",
    HOW_OFTEN: "how_often",
}
"""The can't rows whose note is a reason the Portal words itself. Any other note is the
registry's words for a part the platform can't do."""

COMMAND: Final = re.compile(
    r"^(?:please\s+)?(?:pause|resume|stop|delete|remove|rename|disable|enable|cancel|restart|"
    r"retry|turn|make|change|move|set|run|start|edit|update|add|open|close|create|raise|watch|"
    r"track|monitor)\b",
    re.IGNORECASE,
)
"""A clause that opens with an order, as "Pause the morning check", which no answer to a
question carries out."""
ABOUT_THE_PLANNER: Final = re.compile(
    r"\byou\b.*\b(?:do|help|able|offer)\b|\b(?:abilities|capabilities)\b", re.IGNORECASE
)
"""A question about what the Planner can do, as "what can you do"."""
A_WORKFLOW: Final = (
    r"(?:set\s+up|create|make|build|add)\s+(?:(?:a|an|my|our|the|new|another|one)\s+)*workflows?"
)
"""Making a workflow here, as "create a workflow". Asked how to, it writes nothing in Jira."""
HOW_TO_START: Final = re.compile(
    r"^(?:please\s+)?help(?:\s+(?:me|us))?(?:\s+please)?$|"
    r"\bneed\s+(?:some\s+|a\s+little\s+)?help\b|"
    rf"\bhow\s+(?:do|can|should|could)\s+(?:i|we)\s+(?:start|begin|use|get\s+started|{A_WORKFLOW})\b|"
    rf"\bhow\s+to\s+(?:start|begin|use|get\s+started|{A_WORKFLOW})\b|"
    r"\bhow\s+does\s+(?:this|it|the)(?:\s+(?:app|platform|tool|thing))?\s+work\b|"
    r"\bwhere\s+(?:(?:do|should|can)\s+(?:i|we)\s+|to\s+)(?:start|begin)\b|"
    r"\bwhat(?:\s+is|'s|’s)\s+this\s+(?:(?:app|platform|tool)(?:\s+for)?|for)\W*$|"
    r"^\W*what(?:\s+is|'s|’s)\s+this\W*$|"
    r"\b(?:get(?:ting)?\s+started|steps|guide|tutorial|walkthrough|first\s+time|new\s+here)\b",
    re.IGNORECASE,
)
"""A question about how to start using the app, as "how do I start", "list the steps to use this
app" or "help". "what is this" counts only about the app, or on its own, with nothing after it but
marks, so "what is this error?" or "what is this app error?" is left to the other lanes."""
CAN_IT: Final = re.compile(
    r"^(?:so\s+)?(?:can|could|would|will|does|is)\s+(?:this|it|the\s+(?:app|platform|planner|"
    r"tool|workflow))\s+(?:be\s+able\s+to\s+|able\s+to\s+)?(?P<rest>\w.*)$",
    re.IGNORECASE,
)
"""A question whether the app can do something, as "Could this make a Jira ticket when I ask?".
The app, not the person, is who would do it, so it orders nothing."""
WHEN_THEY_ASK: Final = re.compile(
    r"\s+(?:only\s+)?(?:when(?:ever)?|if)\s+(?:I|we)\s+(?:ask|ask\s+for\s+it|run\s+it|want|"
    r"want\s+it|need\s+it|say\s+so)$",
    re.IGNORECASE,
)
"""Words that only say it runs when the person asks, as "when I ask", which ask for no change."""
SET_UP_BY_THEM: Final = re.compile(r"\b(?:i|we)\s+(?:have\s+|had\s+)?set\s+up\b", re.IGNORECASE)
"""A workflow already set up, as "what I set up"."""

STATE_ANSWERS: Final = (CheckWorkflowsAnswer, WhyStoppedAnswer, NeedsMeAnswer, QuestionAnswer)
"""The answers that read platform state for a question, and set nothing up."""

type Span = tuple[int, int]


@dataclass(frozen=True)
class _Cross:
    """A stretch of the request the answer doesn't do, with why, or the question it asks about
    it. `quote` is the row's own words, kept when the row cut them at its limit."""

    start: int
    end: int
    reason: PartReason
    note: str | None = None
    choices: tuple[str, ...] = ()
    mark: PartMark = "cant"
    quote: str | None = None
    drafter_does: bool = False
    """A can't a draft does with our own blocks, as a post in Teams (the registry's entry)."""


def parts_of(
    read: TaskRead | None,
    request: str,
    answer: PlannerAnswer,
    facts: PlannerFacts | None = None,
) -> list[RequestPart]:
    """Each clause of the request, in order, marked by what `answer` does with it. `read` is the
    model's reading, or None for a refusal made before any model call. `facts` name the person's
    workflows, as the answer read them."""
    text = visible_words(request)
    clauses = [c for c in clauses_of(text) if not polite(text[c[0] : c[1]])]
    if isinstance(answer, FreeReplyAnswer | DidntFollowAnswer):
        mark, reason = _whole_message(answer)
        return [_part(text, c, mark, reason) for c in clauses]
    return with_which_software(read, answer, _marked(read, text, clauses, answer, facts))


def all_answered(request: str) -> list[RequestPart]:
    """Each clause of the request, ticked: for an answer code chose for the whole message before
    any model call, as a follow-up that only asks to fix what the turn before showed."""
    text = visible_words(request)
    return [_part(text, c, "will_do") for c in clauses_of(text) if not polite(text[c[0] : c[1]])]


def all_asked(request: str) -> list[RequestPart]:
    """Each clause of the request, marked with the question code asked back about the whole
    message before any model call, as "Which workflow do you mean?" for "Change the other one."."""
    text = visible_words(request)
    return [_part(text, c, "question") for c in clauses_of(text) if not polite(text[c[0] : c[1]])]


def with_which_software(
    read: TaskRead | None, answer: PlannerAnswer, parts: list[RequestPart]
) -> list[RequestPart]:
    """The parts, with each cross of "I didn't follow this part" or "Ask this on its own" on words
    that only ask to watch more than one thing, as "track them" or "keep an eye on all three",
    saying which software is unclear instead. On their own the words ask "Which software should I
    watch?". Only where "them" can mean nothing but software, by an allow-list: a verb that asks
    for nothing but a watch (`surely_watches_them`), a reading of no ticket, place or workflow,
    and each other part read by an answer about software alone. Words no rule read can name
    anything, as "servers" or "Bob joined", so beside them the cross stays, as it does anywhere
    else."""
    them = [_crossed_watch_of_them(part) for part in parts]
    if not any(them) or (
        read is not None and any((read.search, read.ticket, read.place, read.workflow_words))
    ):
        return parts
    software = _about_software_only(answer)
    others = (part for part, plural in zip(parts, them, strict=True) if not plural)
    if not all(software and part.mark != "cant" for part in others):
        return parts
    return [
        part.model_copy(update={"reason": "which_software"}) if plural else part
        for part, plural in zip(parts, them, strict=True)
    ]


def _crossed_watch_of_them(part: RequestPart) -> bool:
    general = part.reason in ("not_followed", "ask_on_its_own", "which_software")
    return part.mark == "cant" and general and surely_watches_them(part.text)


def _about_software_only(answer: PlannerAnswer) -> bool:
    """Whether the answer reads software and nothing else: a watch with no workflow beside it, a
    can't whose only offer is that watch, the question which software to watch, or a question
    about software or the watchlist alone."""
    match answer:
        case WatchlistAnswer(also=None) | WhichSoftwareAnswer():
            return True
        case CantAnswer(alternative=WatchlistAnswer(also=None)):
            return True
        case QuestionAnswer():
            only_the_watchlist = set(answer.looked_at) <= {"watchlist"}
            return only_the_watchlist and bool(answer.about_software or answer.looked_at)
        case _:
            return False


def _marked(
    read: TaskRead | None,
    text: str,
    clauses: list[Span],
    answer: PlannerAnswer,
    facts: PlannerFacts | None,
) -> list[RequestPart]:
    own = [c for c in clauses if _asks_own_work(read, text[c[0] : c[1]])]
    steps = [c for c in clauses if c not in own and approval_words(text[c[0] : c[1]])]
    if isinstance(answer, STATE_ANSWERS):
        asked = _about_state(text, clauses, _names_of(answer))
        return _answered(text, clauses, asked or _the_only_question(text, clauses), own, steps)
    if isinstance(answer, AbilitiesAnswer):
        about = [c for c in clauses if _about_the_app(text[c[0] : c[1]])]
        return _answered(text, clauses, about, own, steps)
    if isinstance(answer, EditAnswer | PauseAnswer | ResumeAnswer):
        marked = (
            edit_marks(read, text, answer, clauses, facts)
            if isinstance(answer, EditAnswer)
            else switch_marks(read, text, answer, clauses, facts)
        )
        return [
            _part(text, trim(text, m.start, m.end), m.mark, m.reason, choices=m.choices)
            for m in marked
        ]
    if isinstance(answer, RemoveSoftwareAnswer):
        return _removal_parts(text, clauses, facts)
    if isinstance(answer, ExplainAnswer):
        return [_part(text, c, "will_do") for c in clauses]
    crosses = _crosses(read, text, answer)
    alone = len(clauses) == 1
    found: list[RequestPart] = []
    for clause in clauses:
        inside = [c for c in crosses if c.start < clause[1] and c.end > clause[0]]
        if inside:
            found += [_crossed(text, clause, cross, alone) for cross in inside]
        else:
            found.append(_unmarked(answer, text, clause))
    return found


def _removal_parts(text: str, clauses: list[Span], facts: PlannerFacts | None) -> list[RequestPart]:
    """A removal ticks the words that ask for it, and a clause that asks for it again, as "remove
    it". Anything else in its clause comes back as not followed, and each other clause, a second
    removal included, is asked on its own when it asks for something."""
    found = removal_of(text, facts)
    parts: list[RequestPart] = []
    for clause in clauses:
        said = text[clause[0] : clause[1]]
        if found is not None and clause != found.clause and points_back(said):
            parts.append(_part(text, clause, "will_do"))
            continue
        again = None
        if found is not None and clause != found.clause and not _orders(said):
            again = another(found, said)
        if again is not None:
            words = plain(again, TEXT_LIMIT)
            parts.append(RequestPart(text=words, mark="cant", reason="ask_on_its_own"))
            continue
        if found is None or clause != found.clause:
            ask = _asks(text, clause) or _a_task(said) or removal_of(said, facts) is not None
            parts.append(_part(text, clause, "cant", "ask_on_its_own" if ask else "not_followed"))
            continue
        marked = [
            (found.asked, _part(text, found.asked, "will_do")),
            *((span, _part(text, span, "cant", "not_followed")) for span in found.unread),
        ]
        parts += [part for _, part in sorted(marked, key=lambda m: m[0])]
    return parts


def _whole_message(
    answer: FreeReplyAnswer | DidntFollowAnswer,
) -> tuple[PartMark, PartReason | None]:
    """A free reply answers the whole message at once, so every clause gets its one mark: a tick
    for an answer, the question for a clarifying question, and a cross for a can't. The fallback
    followed none of it."""
    match answer:
        case FreeReplyAnswer(form="answer"):
            return "will_do", None
        case FreeReplyAnswer(form="clarify"):
            return "question", None
        case FreeReplyAnswer():
            return "cant", "cant_do"
        case DidntFollowAnswer():
            return "cant", "not_followed"


def _about_the_app(clause: str) -> bool:
    """Whether the clause asks what the Planner can do or how to start using the app, and orders
    nothing, so "help me close the done tickets" is no question about the app. With the task
    state on, a question whether the app can do one thing its abilities do is one too
    (`can_it_do`)."""
    asks = ABOUT_THE_PLANNER.search(clause) or HOW_TO_START.search(clause)
    how = re.sub(A_WORKFLOW, " ", clause, flags=re.IGNORECASE)
    if bool(asks) and not _orders(clause) and not _writes(how):
        return True
    return task_state_on() and can_it_do(clause)


def can_it_do(clause: str) -> bool:
    """Whether the clause asks if the app can do what one of its abilities does, as "Could this
    make a Jira ticket when I ask?": it opens with "can", "could" or the like and the app, and
    what it asks about orders only what an ability gives, with no other system, no change beyond
    the abilities and no field it can't see. "you" is left out, so "Could you make a ticket in
    KAN" stays a request."""
    found = CAN_IT.match(clause.strip())
    if found is None:
        return False
    return within_abilities(WHEN_THEY_ASK.sub("", found.group("rest")))


def within_abilities(rest: str) -> bool:
    """Check the action in a capability question, after identifying who is asking to do it."""
    return (
        orders_only_what_it_can([rest])
        and not other_systems(rest)
        and not changes_beyond_the_abilities(rest)
        and unread_field_in(rest) is None
    )


def _writes(clause: str) -> bool:
    """Whether the clause holds a write, as "delete the old tickets". "what I set up" names a
    workflow they have, and writes nothing."""
    return bool(change_verbs_in(SET_UP_BY_THEM.sub(" ", clause)))


def only_about_the_app(request: str) -> bool:
    """Whether every clause of the request asks what the Planner can do or how to start."""
    text = visible_words(request)
    clauses = [c for c in clauses_of(text) if not polite(text[c[0] : c[1]])]
    return bool(clauses) and all(_about_the_app(text[a:b]) for a, b in clauses)


def a_lone_write(request: str) -> bool:
    """Whether the request is one clause that orders or writes something, as "could you delete
    the old tickets", which no answer to a question carries out. A question, a "don't" and a
    write that names a yes are not: the last is a skip of the yes, which its part answers."""
    text = visible_words(request)
    alone = [(a, b) for a, b in clauses_of(text) if not polite(text[a:b])]
    if len(alone) != 1:
        return False
    clause = text[alone[0][0] : alone[0][1]]
    plain_order = not asks(text, alone[0]) and not negated(clause) and not names_a_yes(clause)
    return plain_order and (_orders(clause) or _writes(clause))


def asks_how_to_start(request: str) -> bool:
    """Whether a clause of the request asks how to start using the app."""
    text = visible_words(request)
    return any(
        _about_the_app(text[a:b]) and HOW_TO_START.search(text[a:b]) for a, b in clauses_of(text)
    )


def _asks(text: str, clause: Span) -> bool:
    """Whether the clause is a question: it opens like one or ends at a question mark."""
    words = text[clause[0] : clause[1]]
    return bool(QUESTION_START.match(words) or re.match(r"\s*\?", text[clause[1] :]))


def _names_of(answer: PlannerAnswer) -> list[str]:
    """The workflow or the software a state answer is about, in the request's words."""
    match answer:
        case CheckWorkflowsAnswer() | WhyStoppedAnswer():
            return [answer.workflow_words] if answer.workflow_words else []
        case QuestionAnswer():
            return answer.about_software
        case _:
            return []


def _orders(clause: str) -> bool:
    return commands_a_change(clause) or COMMAND.match(clause) is not None


def _about_state(text: str, clauses: list[Span], names: list[str]) -> list[Span]:
    """The clauses a state answer answers: each that asks about workflows, approvals or
    software, or names the one the answer is about, and orders nothing. No other is ticked."""
    return [
        c
        for c in clauses
        if not _orders(text[c[0] : c[1]])
        and (
            STATE_WORDS.search(text[c[0] : c[1]])
            or any(locate(text[c[0] : c[1]], n) for n in names)
        )
    ]


def _the_only_question(text: str, clauses: list[Span]) -> list[Span]:
    """The request's one clause when it orders and writes nothing: the answer was chosen for it."""
    alone = [text[a:b] for a, b in clauses if len(clauses) == 1]
    return clauses if alone and not _orders(alone[0]) and not _writes(alone[0]) else []


def _asks_own_work(read: TaskRead | None, clause: str) -> bool:
    found = approval_words(clause)
    quoted = read is not None and read.own_work and locate(clause, read.own_work) is not None
    return (found is not None and found.kind == "own_work") or bool(quoted)


def _answered(
    text: str, clauses: list[Span], asked: list[Span], own: list[Span], steps: list[Span]
) -> list[RequestPart]:
    """An answer to a question sets nothing up: it ticks the clauses it answers. Every other
    clause keeps a cross: one that asks to approve one's own work says why not, one that asks to
    change a workflow's approval step can't be done from the chat, a task or an order beside a
    clause it answers, asked on its own, gets its own answer, and anything else was not
    followed."""
    return [
        _part(text, c, "cant", "own_work", OWN_WORK_NOTE)
        if c in own
        else _part(text, c, "cant", "only_schedule")
        if c in steps
        else _part(text, c, "will_do")
        if c in asked
        else _part(
            text,
            c,
            "cant",
            "ask_on_its_own" if asked and _a_task(text[c[0] : c[1]]) else "not_followed",
        )
        for c in clauses
    ]


def _a_task(clause: str) -> bool:
    """Whether the clause orders something or names part of a task, as "every Friday sum up the
    closed tickets"."""
    task_words = KNOWN_WORDS - FILLER - POLITE
    return _orders(clause) or any(
        w in task_words for w in re.findall(r"[\w'-]+", clause.casefold())
    )


def _part(
    text: str,
    span: Span,
    mark: PartMark,
    reason: PartReason | None = None,
    note: str | None = None,
    choices: tuple[str, ...] = (),
    drafter_does: bool = False,
) -> RequestPart:
    return RequestPart(
        text=plain(text[span[0] : span[1]], TEXT_LIMIT),
        mark=mark,
        reason=reason,
        note=None if note is None else plain(note, NOTE_LIMIT),
        choices=list(choices),
        drafter_does=drafter_does,
    )


def _rows(answer: PlannerAnswer | None) -> list[CantRow]:
    match answer:
        case PartAnswer() | CantAnswer():
            alternative = answer.alternative if isinstance(answer, CantAnswer) else None
            return answer.cant + _rows(alternative)
        case WatchlistAnswer() | SetupCardAnswer():
            return _rows(answer.also)
        case _:
            return []


def _sets_up(answer: PlannerAnswer | None) -> bool:
    match answer:
        case SetupCardAnswer() | PartAnswer():
            return True
        case CantAnswer():
            return _sets_up(answer.alternative)
        case WatchlistAnswer():
            return _sets_up(answer.also)
        case _:
            return False


def _crosses(read: TaskRead | None, text: str, answer: PlannerAnswer) -> list[_Cross]:
    found: list[_Cross] = []
    if isinstance(answer, RefusedAnswer):
        # The answer names the clause that asked it, as the person wrote it.
        at = locate(text, answer.said)
        clauses = [c for c in clauses_of(text) if at and c[0] < at[1] and c[1] > at[0]]
        found += [_refused_cross(c, answer) for c in clauses]
    for row in _rows(answer):
        at = locate(text, row.text)
        if at is None:
            continue
        if row.system is not None and row.text.casefold() == row.system.casefold():
            at = next((c for c in clauses_of(text) if c[0] <= at[0] < c[1]), at)
        reason = REASON_OF_NOTE.get(row.note, "cant_do")
        note = row.note if reason == "cant_do" else None
        drafted = reason == "cant_do" and drafter_does(row.kind, row.text, row.system)
        found.append(_Cross(*at, reason, note, quote=row.text, drafter_does=drafted))
    if read is not None and _sets_up(answer):
        clashes = schedule_clashes(read.schedule, text)
        found += [_Cross(c.start, c.end, c.reason, choices=c.choices) for c in clashes]
        unheld = schedule_unheld(read.schedule, text)
        # A clash already asks about the words, as "weekly or monthly", so they get one cross.
        if unheld is not None and not any(
            c.start < unheld[1] and unheld[0] < c.end for c in clashes
        ):
            found.append(_Cross(*unheld, "how_often"))
        asked = days_asked(read.search, text)
        if asked is not None:
            found.append(_Cross(*asked, "how_many_days", mark="question"))
    return found


def _refused_cross(clause: Span, answer: RefusedAnswer) -> _Cross:
    if answer.reason == "own_work":
        return _Cross(*clause, "own_work", OWN_WORK_NOTE)
    return _Cross(*clause, "cant_do", APPROVAL_SWITCH_NOTE)


def locate(text: str, quote: str) -> Span | None:
    """Where the request writes a row's words, spacing and case aside. A row cut at its limit
    is found by the words it kept."""
    words = re.findall(r"\w+", quote.removesuffix("…"))
    if not words:
        return None
    pattern = r"\W+".join(re.escape(w) for w in words)
    found = re.search(rf"(?<!\w){pattern}", text, re.IGNORECASE)
    return None if found is None else (found.start(), found.end())


def _crossed(text: str, clause: Span, cross: _Cross, alone: bool) -> RequestPart:
    """The cross on its clause. A question that no structure read, beside the rest of the
    request, is asked on its own, whole. A question that is the whole request keeps its cross."""
    if not alone and cross.reason in ("not_followed", "cant_do") and _asks(text, clause):
        return _part(text, clause, "cant", "ask_on_its_own")
    span = trim(text, max(cross.start, clause[0]), min(cross.end, clause[1]))
    part = _part(
        text, span, cross.mark, cross.reason, cross.note, cross.choices, cross.drafter_does
    )
    if cross.quote is not None and cross.quote.endswith("…") and clause[0] <= cross.start:
        return part.model_copy(update={"text": cross.quote})
    return part


def _unmarked(answer: PlannerAnswer, text: str, clause: Span) -> RequestPart:
    """A clause no cross reaches, marked by what the answer does with clauses it read."""
    match answer:
        case WhichSoftwareAnswer():
            return _part(text, clause, "question")
        case RefusedAnswer():
            if _asks(text, clause):
                return _part(text, clause, "cant", "ask_on_its_own")
            if answer.rest:
                return _part(text, clause, "cant", "with_a_yes")
            return _not_offered(text, clause)
        case CantAnswer(alternative=None):
            return _part(text, clause, "cant", "needs_the_rest")
        case _:
            return _part(text, clause, "will_do")


def _not_offered(text: str, clause: Span) -> RequestPart:
    """A clause beside a refusal that offers no set-up: the registry's can't for a change no
    ability makes or a system the platform doesn't reach; "It can't run without the part I
    can't do" for an order an ability gives, or words that say it runs by itself; and not
    followed for words that tell the Planner what to say or that name nothing."""
    words = text[clause[0] : clause[1]]
    if instructs_the_planner(words):
        return _part(text, clause, "cant", "not_followed")
    task = without_runs_by_itself(words)
    if not task:
        return _part(text, clause, "cant", "needs_the_rest")
    note = why_not("schedule", task) or why_not("do", task)
    if note is not None and (changes_beyond_the_abilities(task) or other_systems(task)):
        return _part(text, clause, "cant", "cant_do", note)
    if orders_only_what_it_can([task]):
        return _part(text, clause, "cant", "needs_the_rest")
    return _part(text, clause, "cant", "not_followed")
