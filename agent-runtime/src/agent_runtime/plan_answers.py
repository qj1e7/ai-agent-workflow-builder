"""Facts that can be explained from a tentative plan. No model claims or stored approvals."""

import re
from typing import Literal

from agent_runtime.composed import (
    BOTH_STEPS,
    DAY,
    KEY,
    delivery_blocked,
    different_projects,
    source_project,
    summary_pending,
)
from agent_runtime.contract import CurrentPlan, RowKind
from agent_runtime.reading import BY_HAND, CLOCK, FILLED_IN, JIRA_TICKET, said_schedule
from agent_runtime.task_state import MANUAL

type Topic = Literal[
    "approval",
    "delivery",
    "when",
    "where",
    "name",
    "status",
    "next",
    "preview",
    "empty",
    "limits",
    "source",
    "action",
]


TEAMS_QUESTION = re.compile(
    r"(?:will|would|do|does) (?:you|it|this|the plan) (?:also )?"
    r"(?:post(?: (?:it|anything|an update))?|send (?:it|anything|an update|a message|a notice)) "
    r"(?:to|in|on) (?:microsoft )?teams",
    re.I,
)
LOOKING_BACK = re.compile(
    r"(?:what did (?:we|i) (?:just )?(?:call|name|title) (?:it|this|that|the (?:workflow|plan))|"
    r"what (?:was|is) (?:the|our) (?:plan|workflow) (?:called|named)|"
    r"(?:(?:(?:can|could|would) you (?:please )?)?remind me (?:of )?)?"
    r"what we (?:agreed(?: on)?|decided(?: on)?|settled on)(?: so far| again)?|"
    r"what (?:did we settle|have we settled) on(?: so far)?|"
    r"what were we (?:doing|working on|talking about)|"
    r"what (?:(?:have|had) we (?:agreed|decided)|did we (?:agree|decide))(?: on)?(?: so far)?|"
    r"(?:remind me (?:of )?)?what (?:did (?:i|we) (?:originally )?(?:ask for|ask you to do|want)|"
    r"(?:i|we) (?:originally )?(?:asked for|asked you to do|wanted))(?: again)?|"
    r"what was (?:the|our) plan|where (?:were we|did we leave off))",
    re.I,
)

HERE_NOTE = (
    "I can explain this plan here. Scheduled delivery to this chat isn’t available. "
    "Nothing has been sent."
)
_NOTICE_CONFLICT = "The approval step would send a Teams notice. You asked for no Teams posts."


def _row(plan: CurrentPlan, kind: RowKind) -> str | None:
    values = [
        row.text
        for row in plan.rows
        if row.kind == kind and row.state in ("understood", "changed") and row.text
    ]
    return " and ".join(values) or None


def ambiguous_hour(when: str) -> int | None:
    """Only the one unresolved 'at 9' on this card, just as in the Portal's bareHour."""
    clocks = list(CLOCK.finditer(when))
    if len(clocks) != 1 or not clocks[0]["bare"] or not clocks[0][0].lower().startswith("at "):
        return None
    hour = int(clocks[0]["bare"])
    return hour if 1 <= hour <= 12 else None


def bare_hour(plan: CurrentPlan) -> int | None:
    return ambiguous_hour(_row(plan, "schedule") or "")


type ScheduleField = Literal["often", "day", "at"]


def _by_hand(when: str) -> bool:
    return bool(BY_HAND.fullmatch(when) or MANUAL.fullmatch(when))


def off_step(when: str) -> str | None:
    """The card accepts five-minute steps. Never round the requested time or change its day."""
    if not re.search(r"\d[:.]\d[1-46-9]", when):
        return None
    _, at = said_schedule(when)
    if not at or ":" not in at:
        return None
    hour, minute = map(int, at.split(":"))
    if not minute % 5:
        return None
    before = hour * 60 + minute - minute % 5
    nearby = [f"{n // 60:02}:{n % 60:02}" for n in (before, before + 5) if n < 24 * 60]
    return f"{at} isn’t on a five-minute interval. Try {' or '.join(nearby)}."


def schedule_gaps(when: str) -> list[ScheduleField]:
    """Fields the Portal still asks for on a single schedule. A checked phrase may
    give a day without a time, or a weekly time without the day."""
    if _by_hand(when):
        return []
    gaps: list[ScheduleField] = []
    frequency = DAY.search(when)
    if not frequency:
        gaps.append("often")
    elif re.fullmatch(r"weekly|(?:every|each)\s+week", frequency[0], re.I):
        gaps.append("day")
    if not CLOCK.search(when) or ambiguous_hour(when) or off_step(when):
        gaps.append("at")
    return gaps


def timing(plan: CurrentPlan) -> str:
    when = _row(plan, "schedule")
    if when is None:
        return "We haven’t picked when it should run yet."
    if _by_hand(when):
        return "It would run only when you start it."
    if hour := ambiguous_hour(when):
        return f"You said “{when}”. Did you mean {hour} am or {hour} pm?"
    if problem := off_step(when):
        return f"You said “{when}”. {problem} Which time should I use?"
    gaps = schedule_gaps(when)
    if "often" in gaps:
        return f"You said “{when}”. How often should it run?"
    if "day" in gaps:
        if "at" in gaps:
            return "It would run weekly. Which day and time should I use?"
        return f"{run_time(when)} Which day?"
    if "at" in gaps:
        return f"{run_time(when)} What time should I use?"
    return run_time(when)


def run_time(when: str) -> str:
    if re.match(r"^(?:every|each|at|on|daily|weekly)\b", when, re.I):
        return f"It would run {when[0].lower() + when[1:]}."
    return f"It would run on {when}."


def _project_question(plan: CurrentPlan) -> str | None:
    pair = different_projects(plan)
    if not pair:
        return None
    source = _row(plan, "look_for") or ""
    search = f"look for {_subject(source)}" if 0 < len(source) <= 150 else f"read from {pair[0]}"
    return (
        f"You asked me to {search} and create a ticket in Jira project {pair[1]}. "
        f"This agent can use only one Jira project. {BOTH_STEPS}"
    )


def _ticket_destination(plan: CurrentPlan) -> str | None:
    if (_row(plan, "do") or "").startswith("Create ") and (key := source_project(plan)):
        return (
            "Which Jira project should the new ticket go in? "
            f"You can say “same project” to use {key}."
        )
    return None


def needs_ticket_search(plan: CurrentPlan) -> bool:
    return (
        not plan.ticket
        and not plan.partial
        and any(row.kind == "look_for" and row.state == "missing" for row in plan.rows)
        and any(
            row.kind == "do" and row.text == JIRA_TICKET and row.state == "understood"
            for row in plan.rows
        )
    )


def next_step(plan: CurrentPlan) -> str:
    if question := _project_question(plan):
        return question
    if plan.partial:
        return "There are parts this card can’t cover. Review those before continuing."
    if bare_hour(plan):
        return timing(plan)
    if ticket := plan.ticket:
        if not ticket.project:
            return "Which Jira project should the reminder go in?"
        if not ticket.has_time:
            return timing(plan)
        if not ticket.reminder:
            return "Do you want one reminder ticket or a summary of existing tickets?"
        if not ticket.title:
            return "What title should I use for the reminder ticket?"
        return "You can add details or prepare a reminder draft to review."
    needed: dict[RowKind, str] = {
        "look_for": "Which tickets should it look for?"
        if "jira" in plan.request.lower() or _row(plan, "do") == JIRA_TICKET
        else "What should it look for?",
        "schedule": "When should it run, or would you prefer to start it yourself?",
        "where": "Where should the result go?",
        "do": "What should it do with the results?",
    }
    for row in plan.rows:
        if row.state == "missing":
            if row.kind == "look_for" and needs_ticket_search(plan):
                return "This card needs a Jira search. Which tickets should it use?"
            if row.kind == "where" and (question := _ticket_destination(plan)):
                return question
            if row.kind == "where" and summary_pending(plan) and delivery_blocked(plan):
                return HERE_NOTE
            if row.kind == "where" and summary_pending(plan):
                return (
                    "Where should the summary go? If you want a new Jira ticket, "
                    "tell me which project to put it in."
                )
            if row.kind == "where" and _suggested_ticket(plan):
                return "Check the repository and the Jira project on the card before continuing."
            return needed[row.kind]
    if (when := _row(plan, "schedule")) and schedule_gaps(when):
        return timing(plan)
    if plan.conflict:
        return (
            "You asked for no Teams posts. Choose on the card whether to allow "
            "just the approval notice."
        )
    return "I have the main details. Review the card or tell me what to change."


def _approval(plan: CurrentPlan) -> str:
    deployment = {
        "off": "Approval for going live is off.",
        "always_ask": "An Approver reviews the workflow before it goes live.",
        "ask_by_risk": "Approval for going live depends on the risk of the finished workflow.",
        None: "The approval settings determine who must approve going live.",
    }[plan.approval]
    if summary_pending(plan):
        return (
            f"{deployment} So far this plan only reads and summarises tickets. "
            "There’s no change to approve during a run."
        )
    if not plan.ask_before_writes:
        return f"{deployment} This plan has no separate approval step on each run."
    if not _row(plan, "do"):
        return f"{deployment} We haven’t settled what the workflow would do yet."
    return f"{deployment} If a run makes changes, it also asks an Approver first."


def explain_approval(plan: CurrentPlan) -> str:
    """Follow a request for more detail with the reason for each check on this plan."""
    if not plan.ask_before_writes or not _row(plan, "do"):
        return _approval(plan)
    launch = {
        "always_ask": "An Approver decides whether the workflow can go live.",
        "ask_by_risk": "The risk check decides whether you need approval to go live.",
        "off": "Your team doesn’t require approval to go live.",
        None: "Your team’s settings decide whether you need approval to go live.",
    }[plan.approval]
    if summary_pending(plan):
        return (
            f"{launch} Reading and summarising tickets doesn’t change Jira. "
            "A separate approval step would apply if you chose to create a ticket."
        )
    run = "The separate check on each run lets an Approver review the changes before they happen."
    return " ".join([launch, run, _notice(plan)])


def _notice(plan: CurrentPlan) -> str:
    if plan.conflict:
        # The checkbox only exists once the Portal can show the approval step.
        # Its value belongs to the visible card. Chat cannot set or read it.
        if needs_ticket_search(plan):
            return (
                f"{_NOTICE_CONFLICT} Choose a Jira search first. "
                "Then you can decide whether to allow just that notice."
            )
        return f"{_NOTICE_CONFLICT} The Teams checkbox on the final card covers just that notice."
    if summary_pending(plan):
        return (
            "This summary has no notification step yet. A request to go live is separate. "
            "Asking here sends nothing."
        )
    if plan.ask_before_writes:
        return (
            "If a run needs approval, the Approver gets a notice in Teams. "
            "Asking here sends nothing."
        )
    return "This plan has no Ask an Approver step. Deployment notices depend on approval settings."


def _suggested_ticket(plan: CurrentPlan) -> bool:
    """A release check can propose a ticket the person never mentioned (ADR 0053)."""
    return (_row(plan, "look_for") or "").startswith("New releases of ") and any(
        r.kind == "do" and r.state == "changed" and r.note == FILLED_IN for r in plan.rows
    )


def _piece(plan: CurrentPlan, topic: Topic) -> str:
    match topic:
        case "approval":
            return _approval(plan)
        case "delivery":
            return _notice(plan)
        case "when":
            return timing(plan)
        case "where":
            place = _row(plan, "where")
            if not place:
                if summary_pending(plan):
                    if delivery_blocked(plan):
                        return HERE_NOTE
                    return "We haven’t chosen a destination for the summary yet."
                if _suggested_ticket(plan):
                    return (
                        "We haven’t confirmed a Jira project here. "
                        "Check the project on the card, which may show your team’s default."
                    )
                return _ticket_destination(plan) or "Where should the result go?"
            if place.startswith("Jira project "):
                return f"The new ticket would go {_to(place)}."
            return f"It would go {_to(place)}."
        case "name":
            return f"We called it “{plan.name}”."
        case "status":
            return "No. It’s still a plan. Nothing runs when you ask about it here."
        case "next":
            return next_step(plan)
        case "limits":
            return (
                "You asked me to keep these instructions. " + ". ".join(plan.restrictions) + "."
                if plan.restrictions
                else "There are no extra restrictions on this card."
            )
        case "source":
            if plan.ticket:
                if plan.ticket.reminder:
                    return "It would use your title and details directly, without a ticket search."
                return (
                    "A reminder needs no search. You can also choose to summarise existing tickets."
                )
            source = _row(plan, "look_for")
            return (
                f"It would look for {_subject(source)}."
                if source
                else "Which tickets should it look for?"
            )
        case "action":
            if summary_pending(plan):
                return (
                    "This plan only reads and summarises Jira tickets. "
                    "It won’t create or change a ticket."
                )
            if _suggested_ticket(plan):
                return (
                    "I suggested a Jira ticket to record new releases. "
                    "It’s a guess on the card. No ticket has been created here."
                )
            if action := _row(plan, "do"):
                return f"The card says “{action}”. Asking about it here doesn’t run that step."
            return "We haven’t decided what to do with the results yet."
        case "empty":
            if plan.ticket and plan.ticket.reminder:
                return (
                    "There’s no search to match. Each scheduled run would propose one new ticket."
                )
            # This is the practice expectation, never a claim about a saved or live run.
            source = _row(plan, "look_for")
            if not source or plan.partial:
                return (
                    "I can’t tell from this card what would happen with no results. "
                    + next_step(plan)
                )
            none = "no new releases" if source.startswith("New releases of ") else "no matches"
            return (
                f"If it finds {none}, the check should finish without proposing any changes. "
                "You can verify that in the draft with the “Nothing new to report” practice case."
            )
        case "preview":
            return _preview(plan)


def _subject(text: str) -> str:
    # Begin a row mid-sentence without lowercasing a proper name or project key.
    return re.sub(
        r"^(New releases|Open|Done|Tickets|Bug|Task|Issue|Create|Sum|List|Send|Post|Read|Search)\b",
        lambda m: m[0].lower(),
        text,
    )


def _to(place: str) -> str:
    if re.match(r"^(?:in|on|to|into|under) ", place, re.I):
        return place[0].lower() + place[1:]
    return f"to {place}"


def _preview(plan: CurrentPlan) -> str:
    if ticket := plan.ticket:
        title = f" called “{ticket.title}”" if ticket.title else ""
        action = "one reminder ticket" if ticket.reminder else "one ticket"
        destination = f" in Jira project {ticket.project}" if ticket.project else ""
        words = [
            f"The plan would create {action}{title}{destination}.",
            _approval(plan),
        ]
        if ticket.reminder:
            words.append("There’s no ticket search.")
        if ticket.has_time:
            words.append(timing(plan))
        words.append(next_step(plan))
        return " ".join(words)
    source = _row(plan, "look_for")
    action, place = _row(plan, "do"), _row(plan, "where")
    words = [f"“{plan.name}” is still a plan."]
    when = _row(plan, "schedule")
    gaps = schedule_gaps(when) if when else []
    missing = any(row.state == "missing" for row in plan.rows)
    if not gaps:
        words.append(timing(plan))
    elif missing and not bare_hour(plan):
        # Mention the unfinished schedule, then ask just one question at the end.
        labels = {"often": "how often it runs", "day": "the day", "at": "the time"}
        left = " and ".join(labels[field] for field in gaps)
        words.append(f"You chose “{when}”. We still need {left}.")
    if source:
        words.append(f"It would look for {_subject(source)}.")
    if action:
        if _suggested_ticket(plan):
            words.append(f"I suggested “{action}”. Please check that on the card.")
        elif re.match(r"^(?:Create|Sum|List|Send|Post|Read|Search) ", action):
            step = f"Then it would {_subject(action)}" if source else f"It would {_subject(action)}"
            words.append(step.rstrip(".") + ".")
        else:
            words.append(f"The proposed step is “{action}”.")
    if place:
        words.append(f"The result would go {_to(place)}.")
    if plan.partial:
        words.append("Some parts are still unsupported.")
    if plan.conflict:
        words.append(_NOTICE_CONFLICT if gaps or missing else _notice(plan))
    elif plan.ask_before_writes and action and not summary_pending(plan):
        words.append("An Approver would need to agree before it makes changes.")
    if gaps or missing:
        words.append(next_step(plan))
    return " ".join(words)


def explain(plan: CurrentPlan, topics: list[Topic]) -> str:
    if "status" in topics and "delivery" in topics:
        topics = ["status", *(t for t in topics if t != "status")]
    if "empty" in topics and "preview" in topics:
        topics = [t for t in topics if t != "preview"]
    if "preview" in topics:
        topics = ["preview", *(t for t in topics if t in {"approval", "limits"})]
    elif "approval" in topics and plan.conflict and "delivery" not in topics:
        topics = [*topics, "delivery"]
    if set(topics) & {"preview", "where", "action", "next"} and (
        question := _project_question(plan)
    ):
        # Explain a requested pair of projects without promising that an agent can run it.
        lines: list[str] = []
        if "preview" in topics or "when" in topics:
            lines.append(timing(plan))
        if "delivery" in topics:
            lines.append(_notice(plan))
        if "approval" in topics:
            lines.append(_approval(plan))
        if "limits" in topics:
            lines.append(_piece(plan, "limits"))
        whole = " ".join([*lines, question])
        return whole if len(whole) <= 600 else question
    if "where" in topics:
        # The same plan may read KAN and create a ticket in OPS. Show both roles when
        # the project question doesn't say which one. Use only the confirmed card rows.
        source = _row(plan, "look_for") or ""
        place = _row(plan, "where") or ""
        key = re.search(rf"\bin ({KEY})\b", source)
        if key and (
            summary_pending(plan)
            or (place.startswith("Jira project ") and place != f"Jira project {key[1]}")
        ):
            topics = ["source", *topics]
    answer = " ".join(dict.fromkeys(_piece(plan, topic) for topic in topics))
    if len(answer) > 600:
        # An unusually long card is already visible. Never truncate a restriction or imply that
        # all its contents were covered when the complete answer would exceed the reply limit.
        answer = (
            f"“{plan.name}” is still a plan. The full details are on the card. "
            "Which part would you like to check first?"
        )
        if plan.conflict:
            answer += " " + _notice(plan)
    return answer
