"""Answer delivery questions against a checked report, before any new draft can start."""

import re

from agent_runtime.abilities import capabilities_here
from agent_runtime.composed import COMPOSED_LIMIT, delivery_blocked, summary_pending
from agent_runtime.contract import (
    Answered,
    AnswerRequest,
    Constraint,
    CurrentPlan,
    SetupCardAnswer,
)
from agent_runtime.parts import all_answered
from agent_runtime.plan_answers import HERE_NOTE, explain
from agent_runtime.plan_changes import clarify
from agent_runtime.reading import clauses_of
from agent_runtime.task_state import NEVER, NO_TICKET, constraints_in

_DESTINATION_QUESTION = re.compile(
    r"where (?:will|would|can|do) (?:i|we) (?:see|find|get|receive) "
    r"(?:it|(?:the |my )?(?:results?|summary|report|output|digest))",
    re.I,
)
_HERE = re.compile(
    r"(?:(?:could|can|would|will) you )?(?:please )?(?:just |only )?"
    r"(?:(?:show|give|display|keep|put|share) (?:me )?"
    r"(?:(?:the |my |this )?(?:results?|summary|report|output|digest)|it|this|that)"
    r"(?: (?:to|for) me)? )?(?:(?:right |just )?here|in (?:the |this )?chat)"
    r"(?: only| instead| please)?",
    re.I,
)
_DELIVERY = re.compile(
    r"(?:(?:could|can|would|will) (?:you|we) )?(?:please |just )?"
    r"(?:(?:post|send|share|deliver|forward|email|mail|message|put|save|publish|drop|"
    r"route|write|export|show|display)\b|(?:to |in |via |on |use )?"
    r"(?:(?:our|my|the) )?(?:microsoft )?(?:teams|slack|email|confluence|chat)\b)",
    re.I,
)


def _without_delivery(
    request: AnswerRequest, plan: CurrentPlan, restrictions: list[str]
) -> Answered:
    """This changes only the restrictions on an unfinished summary. It adds no action."""
    if not request.changes_workflows:
        return clarify(request, explain(plan, ["preview"]))
    extra = list(dict.fromkeys(r for r in restrictions if r not in plan.restrictions))
    if not extra:
        return clarify(request, HERE_NOTE)
    task = ". ".join([plan.request.rstrip(". "), *extra]) + "."
    rules = constraints_in(task, clauses_of(task))
    if (
        len(task) > COMPOSED_LIMIT
        or any(len(instruction) > 200 for instruction in extra)
        or len(rules) > 8
        or [rule.said for rule in rules] != [*plan.restrictions, *extra]
        or plan.conflict
    ):
        return clarify(
            request,
            "The report is unchanged. I haven’t sent anything. Which restriction should I keep?",
        )
    card = SetupCardAnswer(
        name=plan.name,
        ask_before_writes=plan.ask_before_writes,
        rows=[
            row.model_copy(update={"note": HERE_NOTE}) if row.kind == "where" else row
            for row in plan.rows
        ],
        constraints=[
            Constraint(text=rule.said, blocks_delivery=rule.kind == "never" and rule.place is None)
            for rule in rules
        ],
    )
    return Answered(answer=card, request=task, changed=["constraint"], parts=all_answered(task))


def delivery_reply(request: AnswerRequest, plan: CurrentPlan, words: str) -> Answered | None:
    if not summary_pending(plan):
        return None
    # A preview can include an explicit instruction to keep the result private.
    parts = [s.strip() for s in re.split(r"[.?!;,]+(?:\s+|$)", words) if s.strip()]
    if not parts:
        return None
    here = _HERE.fullmatch(parts[0])
    rest = parts[1:] if here else parts
    if rest and all(
        NO_TICKET.fullmatch(part) or (match := NEVER.fullmatch(part)) and not match["place"]
        for part in rest
    ):
        return _without_delivery(request, plan, rest)
    if here and not rest:
        return clarify(request, f"{explain(plan, ['source', 'when'])} {HERE_NOTE}")
    asking = _DESTINATION_QUESTION.fullmatch(words)
    if (
        not asking
        and not _DELIVERY.match(words)
        and not re.match(
            r"(?:create|make|draft|open|a|one) (?:one |a )?(?:new )?(?:jira )?ticket\b", words, re.I
        )
    ):
        return None
    if delivery_blocked(plan):
        return clarify(
            request,
            "You asked to keep this report here. I’ve left delivery off. "
            "Choose New chat if you want a separate workflow that sends or writes results.",
        )
    can_create = (
        request.changes_workflows
        and "jira.create" not in request.not_ready_here
        and any(
            capability.id == "jira.create" and capability.state == "ready"
            for capability in capabilities_here(request.ready_here)
        )
    )
    if not can_create:
        return clarify(request, f"{explain(plan, ['source', 'when'])} {HERE_NOTE}")
    return clarify(
        request,
        f"{explain(plan, ['source', 'when'])} This report can go in a new Jira ticket. "
        "I can explain the plan here. Scheduled delivery to this chat or a Teams channel "
        "isn’t available on this card. Which would you prefer?",
    )
