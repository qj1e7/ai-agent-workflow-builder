"""Checks for a correction of a single tentative card (ADR 0083).

A title, trigger or missing Jira detail can reuse the checked rows. Apply the same title,
trigger, constraint and word checks as for a new card. Other field changes
go through the full reader. Its interpretation must still match the fields the person edited.
"""

import re

from agent_runtime.composed import Composed, schedule_in, summary_pending
from agent_runtime.contract import (
    Answered,
    AnswerRequest,
    AnswerResult,
    Constraint,
    CurrentPlan,
    FreeReplyAnswer,
    ModelProblem,
    PartAnswer,
    RefusedAnswer,
    RowKind,
    SetupCardAnswer,
    UnderstoodRow,
)
from agent_runtime.parts import all_answered, all_asked
from agent_runtime.reading import clauses_of, render_schedule, schedule_clashes
from agent_runtime.reminders import revised_ticket
from agent_runtime.task_state import (
    TEAM_ZONE,
    TEAMS_NOTICE,
    ZONE,
    constraints_in,
    title_in,
)


def clarify(request: AnswerRequest, question: str, choices: list[str] | None = None) -> Answered:
    """A failed correction stays a question. It cannot turn into a new standalone task."""
    return Answered(
        answer=FreeReplyAnswer(
            text=question,
            form="clarify" if choices else "answer",
            choices=choices or [],
            context="plan",
        ),
        parts=all_asked(request.task),
    )


def _constraints(plan: CurrentPlan, task: str) -> list[Constraint] | None:
    # Verify the original restrictions are still in the composition, including their conflict.
    kept: list[Constraint] = []
    for c in constraints_in(task, clauses_of(task)):
        if c.said not in plan.restrictions:
            continue
        notice = c.kind == "never" and c.place == "Teams" and plan.ask_before_writes
        kept.append(
            Constraint(
                text=c.said,
                note=TEAMS_NOTICE if notice else None,
                blocks_delivery=c.kind == "never" and c.place is None and summary_pending(plan),
            )
        )
    if [c.text for c in kept] != plan.restrictions or any(c.note for c in kept) != plan.conflict:
        return None
    return kept


def proposed_schedule(request: AnswerRequest, task: str) -> UnderstoodRow | Answered:
    phrase = schedule_in(task)
    if phrase is not None:
        if any(not TEAM_ZONE.fullmatch(m.group()) for m in ZONE.finditer(phrase)):
            return clarify(
                request, "Schedules use Singapore time. What time in Singapore works for you?"
            )
        clock = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)\b", phrase, re.I)
        if clock and (not 1 <= int(clock[1]) <= 12 or int(clock[2] or 0) > 59):
            return clarify(request, "Which time did you mean? Try 10 am or 14:30.")
        rendered = render_schedule(phrase, task).row
        if rendered.state == "understood" and not schedule_clashes(phrase, task):
            return rendered
    return clarify(request, "What day and time should I put on the plan?")


def revise_details(request: AnswerRequest, plan: CurrentPlan, change: Composed) -> Answered | None:
    """After the word rule and composition, amend only the fields the person named.
    A partial card requires a full reading so its crosses and open questions stay accounted for."""
    fields = set(change.changed)
    if plan.partial or not request.changes_workflows:
        return None
    if fields - {"title", "schedule", "by_hand"} and not change.filled:
        if plan.ticket:
            return clarify(request, "I’ve kept the ticket as it is. Which part should change?")
        return None
    task = change.request
    name = plan.name
    if "title" in fields:
        title = title_in(task, clauses_of(task))
        if title is None:
            return clarify(request, "What short name should I use for the plan?")
        name = title.title
    rows = plan.rows
    if change.filled:
        filled = {row.kind: row for row in change.filled}
        rows = [filled.get(row.kind, row) for row in rows]
    if fields & {"by_hand", "schedule"}:
        if sum(row.kind == "schedule" for row in rows) != 1:
            return clarify(request, "Which schedule would you like to change?")
        when = proposed_schedule(request, task)
        if isinstance(when, Answered):
            return when
        rows = [when if row.kind == "schedule" else row for row in rows]
    if plan.ticket and (ticket := revised_ticket(plan, rows, name, task, list(change.changed))):
        return clarify(request, ticket) if isinstance(ticket, str) else ticket
    kept = _constraints(plan, task)
    if kept is None:
        return clarify(request, "I couldn’t keep all your restrictions. Which part should change?")
    card = SetupCardAnswer(
        name=name, rows=rows, constraints=kept, ask_before_writes=plan.ask_before_writes
    )
    return Answered(
        answer=card, parts=all_answered(task), request=task, changed=list(change.changed)
    )


def _stable(plan: CurrentPlan, answer: PartAnswer | SetupCardAnswer, change: Composed) -> bool:
    """A rereading may not silently change the action, remove an instruction or add a card."""
    if isinstance(answer, SetupCardAnswer) and answer.also is not None:
        return False
    if plan.ask_before_writes != answer.ask_before_writes:
        return False
    if not set(plan.restrictions).issubset(c.text for c in answer.constraints):
        return False
    fields = set(change.changed)
    if (
        "title" not in fields
        and title_in(plan.request, clauses_of(plan.request))
        and plan.name != answer.name
    ):
        return False
    flexible: set[RowKind] = set()
    if fields & {"schedule", "by_hand"}:
        flexible.add("schedule")
    if fields & {"look_for", "project"}:
        flexible.add("look_for")
    if fields & {"destination", "project"}:
        flexible.add("where")

    def fixed(rows: list[UnderstoodRow]) -> list[tuple[RowKind, str, str]]:
        return [(r.kind, r.text, r.state) for r in rows if r.kind not in flexible]

    return fixed(plan.rows) == fixed(answer.rows)


def checked_reading(request: AnswerRequest, change: Composed, result: AnswerResult) -> AnswerResult:
    if isinstance(result, ModelProblem):
        return result
    plan = request.facts.current_plan if request.facts else None
    if plan is not None:
        card = result.answer
        if isinstance(card, RefusedAnswer):
            return result
        if not isinstance(card, SetupCardAnswer | PartAnswer) or not _stable(plan, card, change):
            return clarify(
                request,
                f"I couldn’t make just that change to “{plan.name}”. "
                "The plan is unchanged. Which detail should I use?",
            )
        # A change never hands a partial or failed reading off to the workflow drafter.
        result = result.model_copy(update={"asks_for_a_task": False})
    return result.model_copy(update={"request": change.request, "changed": list(change.changed)})
