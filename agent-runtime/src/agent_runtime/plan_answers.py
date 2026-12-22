"""Facts that can be explained from a tentative plan. No model claims or stored approvals."""

import re
from typing import Literal

from agent_runtime.composed import KEY, source_project
from agent_runtime.contract import CurrentPlan, RowKind
from agent_runtime.task_state import BY_HAND_ROW

type Topic = Literal[
    "approval", "delivery", "when", "where", "name", "status", "next", "preview", "limits", "source"
]


def _row(plan: CurrentPlan, kind: RowKind) -> str | None:
    values = [
        row.text
        for row in plan.rows
        if row.kind == kind and row.state in ("understood", "changed") and row.text
    ]
    return " and ".join(values) or None


def timing(plan: CurrentPlan) -> str:
    when = _row(plan, "schedule")
    if when is None:
        return "We haven’t picked when it should run yet."
    if when == BY_HAND_ROW:
        return "It would run only when you start it."
    return run_time(when)


def run_time(when: str) -> str:
    if re.match(r"^(?:every|each|at|on|daily|weekly)\b", when, re.I):
        return f"It would run {when[0].lower() + when[1:]}."
    return f"It would run on {when}."


def next_step(plan: CurrentPlan) -> str:
    if plan.partial:
        return "There are parts this card can’t cover. Review those before continuing."
    needed: dict[RowKind, str] = {
        "look_for": "Which tickets should it look for?"
        if "jira" in plan.request.lower()
        else "What should it look for?",
        "schedule": "When should it run, or would you prefer to start it yourself?",
        "where": "Where should the result go?",
        "do": "What should it do with the results?",
    }
    for row in plan.rows:
        if row.state == "missing":
            if row.kind == "where" and (key := source_project(plan)):
                return (
                    "Which Jira project should the new ticket go in? "
                    f"You can say “same project” to use {key}."
                )
            return needed[row.kind]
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
    run = "The separate check on each run lets an Approver review the changes before they happen."
    return " ".join([launch, run, _notice(plan)])


def _notice(plan: CurrentPlan) -> str:
    if plan.conflict:
        return (
            "The approval step would send a Teams notice. You asked for no Teams posts. "
            "You can decide on the card whether to allow that notice."
        )
    if plan.ask_before_writes:
        return "If a run needs an Approver, the approval step sends a notice in Teams."
    return "This plan has no Ask an Approver step. Deployment notices depend on approval settings."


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
                return "Where should the result go?"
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
            source = _row(plan, "look_for")
            return (
                f"It would look for {_subject(source)}."
                if source
                else "Which tickets should it look for?"
            )
        case "preview":
            return _preview(plan)


def _subject(text: str) -> str:
    # Begin a row mid-sentence without lowercasing a proper name or project key.
    return re.sub(
        r"^(Open|Done|Tickets|Bug|Task|Issue|Create|Sum|List|Send|Post|Read|Search)\b",
        lambda m: m[0].lower(),
        text,
    )


def _to(place: str) -> str:
    if re.match(r"^(?:in|on|to|into|under) ", place, re.I):
        return place[0].lower() + place[1:]
    return f"to {place}"


def _preview(plan: CurrentPlan) -> str:
    source = _row(plan, "look_for")
    action, place = _row(plan, "do"), _row(plan, "where")
    words = [f"“{plan.name}” is still a plan.", timing(plan)]
    if source:
        words.append(f"It would look for {_subject(source)}.")
    if action:
        if re.match(r"^(?:Create|Sum|List|Send|Post|Read|Search) ", action):
            step = f"Then it would {_subject(action)}" if source else f"It would {_subject(action)}"
            words.append(step.rstrip(".") + ".")
        else:
            words.append(f"The proposed step is “{action}”.")
    if place:
        words.append(f"The result would go {_to(place)}.")
    if plan.partial:
        words.append("Some parts are still unsupported.")
    if plan.conflict:
        words.append(_notice(plan))
    elif plan.ask_before_writes and action:
        words.append("An Approver would need to agree before it makes changes.")
    if any(r.state == "missing" for r in plan.rows):
        words.append(next_step(plan))
    return " ".join(words)


def explain(plan: CurrentPlan, topics: list[Topic]) -> str:
    if "preview" in topics:
        topics = ["preview", *(t for t in topics if t in {"approval", "limits"})]
    elif "approval" in topics and plan.conflict and "delivery" not in topics:
        topics = [*topics, "delivery"]
    if "where" in topics:
        # The same plan may read KAN and create a ticket in OPS. Show both roles when
        # the project question doesn't say which one. Use only the confirmed card rows.
        source = _row(plan, "look_for") or ""
        place = _row(plan, "where") or ""
        key = re.search(rf"\bin ({KEY})\b", source)
        if key and place.startswith("Jira project ") and place != f"Jira project {key[1]}":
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
