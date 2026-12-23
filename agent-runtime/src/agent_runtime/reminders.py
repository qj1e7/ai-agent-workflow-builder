"""One recurring Jira ticket can be a reminder or use an actual search.

The choices are typed card data. Only a complete reminder produces a checked
handoff. No chat history, guessed title, placeholder query or approval is used.
"""

import re

from agent_runtime.abilities import approval_words
from agent_runtime.composed import DAY_NAMES, KEY, TIME, project_word
from agent_runtime.contract import (
    Answered,
    AnswerRequest,
    CurrentPlan,
    RecurringTicket,
    SetupCardAnswer,
    TaskField,
    UnderstoodRow,
)
from agent_runtime.parts import all_answered
from agent_runtime.planner import arrange, missing_row
from agent_runtime.reading import (
    JIRA_TICKET,
    READ_FROM,
    PlaceRead,
    clauses_of,
    render_place,
    render_schedule,
    when_said,
)
from agent_runtime.task_state import TEAM_ZONE, task_state_on, title_in

_DAY = rf"(?:every|each) (?:{DAY_NAMES}|weekday|day)"
_WHEN = rf"{_DAY}(?: (?:{TIME.pattern})(?: (?:{TEAM_ZONE.pattern}))?)?"
_RECURRING_TICKET = re.compile(
    rf"(?i:(?:please )?(?:(?P<first>{_WHEN}),? )?"
    r"(?P<action>(?:create|raise|file|open|draft) (?:a|an|one) (?:new )?(?:jira )?"
    r"(?:(?P<reminder>reminder)(?: ticket| issue)?|ticket|issue)))"
    r"(?: (?P<place>(?i:in (?:my (?:jira )?project|"
    rf"(?:jira )?(?:project )?(?P<key>(?-i:{KEY}))))))?"
    rf"(?i:(?: (?P<last>{_WHEN}))?(?: (?:called|named|titled) (?P<title>.+))?)"
)
# A bare, capitalised question or field name isn't a project selection. An explicit
# “use project …” still works for teams whose project key is one of these words.
_AMBIGUOUS_KEYS = frozenset(
    [
        "WHO",
        "HOW",
        "WHAT",
        "WHICH",
        "HELP",
        "JIRA",
        "PROJECT",
        "TICKET",
        "REMINDER",
        "DETAILS",
    ]
)
_PROJECT = re.compile(
    rf"(?i:(?P<lead>(?:please )?(?:in |use |(?:change|switch|move) (?:it |(?:the )?project )?to )?"
    rf"(?:jira )?(?:project )?)(?P<key>(?-i:{KEY}))(?: instead)?)"
)
_REMINDER = re.compile(
    r"(?i:(?:(?:why do i need to search for tickets|why (?:is |do we need )a search)\? |"
    r"(?:i (?:don['’]t|do not) want a search|no (?:ticket )?search(?: needed)?)[.,! ]+)?"
    r"(?:i (?:just )?(?:want|need) |(?:please |just )?(?:create |make |use )?)"
    r"(?:(?:a|one|single) )?(?:new )?(?:jira )?reminder(?: ticket| issue)?"
    rf"(?: in (?:jira )?(?:project )?(?P<key>(?-i:{KEY})))?"
    rf"(?: (?P<day>{_DAY}))?(?: (?:called|named|titled) (?P<title>.+))?)"
)
_NO_SEARCH = re.compile(
    r"(?:i (?:don['’]t|do not) (?:need|want) a search|no (?:ticket )?search(?: needed)?|"
    r"(?:skip|without) (?:the |a )?(?:ticket )?search|(?:don['’]t|do not) search(?: for tickets)?)",
    re.I,
)
_DETAILS = re.compile(r"(?:details|description|ticket details|ticket description):\s*(.+)", re.I)
_ABOUT_REMINDERS = re.compile(
    r"\b(?:reminders?|search(?:ing)?(?: for tickets)?|(?:ticket )?(?:details|description):)", re.I
)
# The title and details are literal Jira fields, never expressions or another
# instruction. The checker and n8n both interpret some punctuation specially.
_LITERAL = r"[\w][\w \-–—,:&'’()/+!#]*"
WITH_APPROVAL = "Ask an Approver before creating it"
_NO_STEP = "No need to ask anyone"
_HANDOFF = re.compile(
    rf"(?P<when>Every (?i:{DAY_NAMES}|weekday|day) at (?:[01]\d|2[0-3]):[0-5]\d Singapore time), "
    rf"create one reminder ticket in Jira project (?P<key>{KEY})\. "
    rf"Call it (?P<title>{_LITERAL})\.(?: Details: (?P<body>{_LITERAL})\.)? "
    rf"(?P<step>{WITH_APPROVAL}|{_NO_STEP})\."
)
_NAME_HELP = "What short title should the ticket have? Try “Call it Weekly housekeeping.”"


def _literal(text: str, limit: int) -> bool:
    return (
        len(text) <= limit
        and bool(re.fullmatch(_LITERAL, text))
        and not re.search(
            r"(?i)(?:\band\b|[,!:])\s+(?:send|change|email|create|drop|delete|ask|post|"
            r"also|then|notify|do not|don['’]t|never|skip|remove|deploy|run)\b",
            text,
        )
        and approval_words(text) is None
    )


def reminder_details(text: str) -> bool:
    return _literal(text, 200)


def reminder_title(text: str) -> str | None:
    phrase = f"Call it {text}"
    title = title_in(phrase, clauses_of(phrase))
    if title and title.title == text.strip("\"'“”‘’") and _literal(title.title, 60):
        return title.title
    return None


def reminder_fields(words: str) -> re.Match[str] | None:
    """Only our exact handoff grammar can select the short drafting path."""
    match = _HANDOFF.fullmatch(words)
    if (
        not match
        or not project_word(match["key"])
        or not reminder_title(match["title"])
        or (match["body"] and not reminder_details(match["body"]))
    ):
        return None
    return match


def _words(card: SetupCardAnswer, ticket: RecurringTicket) -> str:
    """Rebuild from checked fields only. A missing time or title stays missing."""
    said = when_said(card.rows[0].text)
    day = {"weekdays": "weekday", "every_day": "day"}.get(
        said.day or "", (said.day or "").capitalize()
    )
    when = f"Every {day}" if day else card.rows[0].text
    if day and said.at:
        when += f" at {said.at} Singapore time"
    place = f" in Jira project {ticket.project}" if ticket.project else ""
    words = f"{when}, create one reminder ticket{place}."
    if ticket.title:
        words += f" Call it {ticket.title}."
    if ticket.details:
        words += f" Details: {ticket.details}."
    return f"{words} {WITH_APPROVAL if card.ask_before_writes else _NO_STEP}."


def recurring_ticket(words: str) -> SetupCardAnswer | None:
    """An explicit single-ticket request. Keep its search optional until the
    person describes what belongs in the ticket. Never guess a project."""
    if not re.search(r"(?i)\b(?:ticket|issue|reminder)\b", words):
        return None
    rule = approval_words(words)
    if rule is not None and rule.kind != "no_step":
        return None
    task = words if rule is None else rule.rest
    match = _RECURRING_TICKET.fullmatch(task.rstrip(" .!,"))
    if not match or bool(match["first"]) == bool(match["last"]):
        return None
    key = match["key"]
    reminder = bool(match["reminder"])
    title = reminder_title(match["title"]) if match["title"] else None
    if key is None and (
        not reminder or not re.search(r"(?i)\b(?:jira|ticket|issue)\b", match["action"])
    ):
        return None
    if (key and not project_word(key)) or (match["title"] and not title):
        return None
    if (reminder or title) and not task_state_on():
        return None
    # Never extract a preference out of a title. After a title it must be a separate clause.
    if (
        rule
        and title
        and any(
            start >= match.start("title") and not words[:start].rstrip().endswith((",", ".", ";"))
            for start, _ in rule.phrases
        )
    ):
        return None
    schedule = render_schedule(match["first"] or match["last"], words).row
    place = (
        render_place(PlaceRead(project=key, said=match["place"]), words).row
        if key
        else missing_row("where")
    )
    if schedule.state != "understood" or (key and place.state != "understood"):
        return None
    action = UnderstoodRow(
        kind="do", text=JIRA_TICKET, state="understood", note=READ_FROM.format(match["action"])
    )
    rows = arrange([schedule, action, place])
    ticket = RecurringTicket(
        project=key, reminder=reminder, title=title, has_time=bool(when_said(schedule.text).at)
    )
    return SetupCardAnswer(
        name=title or (f"Recurring ticket in {key}" if key else "Recurring Jira reminder"),
        rows=_reminder_rows(rows) if reminder else rows,
        ask_before_writes=rule is None,
        ticket=ticket if task_state_on() else None,
    )


def _reminder_rows(rows: list[UnderstoodRow]) -> list[UnderstoodRow]:
    return [
        rows[0],
        UnderstoodRow(kind="look_for", state="understood", text="No ticket search"),
        UnderstoodRow(kind="do", state="understood", text="Create one reminder ticket"),
        rows[3],
    ]


def ticket_answer(
    card: SetupCardAnswer, typed: str, changed: list[TaskField] | None = None
) -> Answered:
    """Only the full reminder may go to the general drafter, by a separate button."""
    target = card.ticket
    composed = _words(card, target) if target and target.reminder else typed if changed else None
    return Answered(
        answer=card, parts=all_answered(composed or typed), request=composed, changed=changed or []
    )


def revised_ticket(
    plan: CurrentPlan, rows: list[UnderstoodRow], name: str, task: str, changed: list[TaskField]
) -> Answered | str | None:
    """A real filter completes a regular search card. A reminder never gets one."""
    target = plan.ticket
    if not target or (not target.reminder and changed == ["look_for"]):
        return None
    if set(changed) - {"title", "schedule"}:
        return "Which project, title or schedule should I change for this recurring ticket?"
    if "title" in changed and not reminder_title(name):
        return _NAME_HELP
    clock = when_said(rows[0].text)
    if not clock.day or clock.left_out or (target.has_time and not clock.at):
        return "What day and time should the reminder use in Singapore?"
    ticket = target.model_copy(
        update={"title": name if "title" in changed else target.title, "has_time": bool(clock.at)}
    )
    card = SetupCardAnswer(
        name=name, rows=rows, ask_before_writes=plan.ask_before_writes, ticket=ticket
    )
    return ticket_answer(card, task, changed)


def reminder_choice(request: AnswerRequest, plan: CurrentPlan, words: str) -> Answered | str | None:
    ticket = plan.ticket
    if not ticket or plan.partial or not request.changes_workflows or len(plan.rows) != 4:
        return None
    project = _PROJECT.fullmatch(words) if ticket.reminder else None
    if project and ticket.project and not project["lead"]:
        project = None
    detail = _DETAILS.fullmatch(words)
    choice = _REMINDER.fullmatch(words)
    if not (project or detail or choice or _NO_SEARCH.fullmatch(words)):
        if _ABOUT_REMINDERS.search(words) and not re.match(
            r"(?i)(?:call|name|rename|title) (?:it|this|the ticket)\b", words
        ):
            if ticket.reminder:
                return "This reminder creates one ticket without a search. The plan hasn’t changed."
            return (
                "A reminder doesn’t need a search. Do you want one reminder ticket, "
                "or a summary of existing tickets?"
            )
        return None
    if (
        plan.conflict
        or plan.restrictions
        or any(row.state != "understood" for row in (plan.rows[0], plan.rows[2]))
        or (ticket.project and plan.rows[3].state != "understood")
    ):
        return "Which instructions should apply to the reminder? I’ve kept your current plan."
    changes: list[TaskField] = [] if ticket.reminder else ["look_for"]
    rows = _reminder_rows(plan.rows)
    key = ticket.project
    if project or (choice and choice["key"]):
        if project:
            key = project["key"]
            if not project["lead"] and key in _AMBIGUOUS_KEYS:
                return (
                    "Which Jira project should the reminder go in? Type “Use project” and its key."
                )
        elif choice:
            key = choice["key"]
            if ticket.project and key != ticket.project:
                return f"Should the new ticket go in {ticket.project} or {key}?"
        if not key or not project_word(key) or request.task.rstrip().endswith("?"):
            return "Which Jira project should the reminder go in?"
        rows[3] = render_place(PlaceRead(project=key, said=words), words).row
        if rows[3].state != "understood":
            return "Which Jira project should the reminder go in?"
        if key != ticket.project:
            changes.append("destination")
    title = ticket.title
    body = ticket.details
    if choice:
        if choice["day"] and when_said(choice["day"]).day != when_said(plan.rows[0].text).day:
            return f"Should I keep “{plan.rows[0].text}” or change the day first?"
        if choice["title"]:
            title = reminder_title(choice["title"])
            if not title:
                return _NAME_HELP
            if title != ticket.title:
                changes.append("title")
    if detail:
        body = detail[1].strip()
        if not reminder_details(body):
            return "Please give me one line of plain text for the details, up to 200 characters."
        changes.append("details")
    if not changes:
        return "This is already one reminder ticket. There’s no ticket search."
    card = SetupCardAnswer(
        name=title or (f"Recurring ticket in {key}" if key else plan.name),
        rows=rows,
        ticket=ticket.model_copy(
            update={"reminder": True, "project": key, "title": title, "details": body}
        ),
        ask_before_writes=plan.ask_before_writes,
    )
    return ticket_answer(card, words, changes)
