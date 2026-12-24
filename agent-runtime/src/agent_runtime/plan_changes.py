"""Checks for a correction of a single tentative card (ADR 0083).

A title, trigger or missing Jira detail can reuse the checked rows. Apply the same title,
trigger, constraint and word checks as for a new card. Other field changes
go through the full reader. Its interpretation must still match the fields the person edited.
"""

import re
from typing import Final

from agent_runtime.composed import (
    KEEPS_THE_REST,
    Composed,
    composed_request,
    schedule_in,
    summary_pending,
)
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
from agent_runtime.plan_answers import off_step, timing
from agent_runtime.reading import (
    BY_HAND,
    clauses_of,
    render_schedule,
    said_schedule,
    schedule_clashes,
)
from agent_runtime.reminders import revised_ticket
from agent_runtime.task_state import (
    BY_HAND_ROW,
    MANUAL,
    TEAM_ZONE,
    TEAMS_NOTICE,
    ZONE,
    constraints_in,
    title_in,
)

KEEP_TIME: Final = "Keep the current schedule"


def suggested_time(plan: CurrentPlan) -> str | None:
    """An optional alternative leaves the current time usable. An unresolved choice does not."""
    choices = plan.schedule_choices
    return choices[0] if len(choices) == 2 and choices[1] == KEEP_TIME else None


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


_MANUAL_SWITCH = re.compile(
    r"(?:(?:make|change|switch|set) (?:it |that |this |the (?:schedule|trigger) )?"
    r"(?:to )?(?:manual(?: only)?|on demand)|(?:remove the|no) schedule|"
    r"(?:just )?run it on demand|i (?:only want it to run|want it to run only) when i ask)\b",
    re.I,
)


def manual_switch(
    request: AnswerRequest, plan: CurrentPlan, words: str
) -> Composed | Answered | None:
    """A switch to manual replaces the trigger. Asking to run once or as well cannot do that."""
    text = re.sub(r"^(?:(?:actually|please|sorry)[, ]+|no, )+", "", words.rstrip(".! "), flags=re.I)
    if re.fullmatch(
        r"(?:can|could) (?:(?:i|we) run it|it run) (?:manually|on demand)(?: too| as well)?\??",
        text,
        re.I,
    ):
        return clarify(
            request,
            "This is still a plan. Once it’s live, an Operator can use Run now if the "
            "workflow supports it. That keeps the schedule. Nothing has started.",
        )
    if re.match(
        r"(?:(?:can|could|would) you )?(?:run|start) (?:it |this |that )?"
        r"(?:(?:right )?now\b|manually(?: now)?\??$)",
        text,
        re.I,
    ):
        return clarify(
            request,
            "This is still a plan. I can’t start a run here. "
            "To replace the schedule, say “Manual only”.",
        )
    if polite := re.match(
        r"(?:can|could|would) (?:you|we) (?=make|change|switch|set|remove)", text, re.I
    ):
        text = text[polite.end() :].removesuffix("?")
    text = re.sub(r",? (?:instead|please)$", "", text, flags=re.I)
    probe = re.sub(
        r"^(?:(?:don['’]t|do not|never|no(?! schedule\b)|also|(?:can|could|would) (?:i|we|you)) "
        r"|keep [\w ]+ and )",
        "",
        text,
        flags=re.I,
    )
    match = _MANUAL_SWITCH.match(probe) or MANUAL.match(probe) or BY_HAND.match(probe)
    if not match:
        return None
    if not request.changes_workflows:
        return clarify(request, "Only an Operator can change the schedule. The plan is unchanged.")
    if probe != text and re.match(r"(?:don['’]t|do not|never|no)\b", text, re.I):
        return clarify(request, "I’ve left the schedule unchanged.")
    tail = re.sub(r"^(?:[,.;] | and )(?:and )?", "", probe[match.end() :], flags=re.I)
    if probe != text or (
        tail
        and tail.casefold() not in {"no schedule", "manual only"}
        and not KEEPS_THE_REST.fullmatch(tail)
    ):
        return clarify(
            request,
            "The plan is unchanged. Say “Manual only” to replace just the schedule.",
        )
    rows = [row for row in plan.rows if row.kind == "schedule"]
    when = schedule_in(plan.request)
    if (
        len(rows) != 1
        or plan.partial
        or (plan.schedule_choices and not suggested_time(plan))
        or (request.facts and request.facts.open_draft)
        or (request.previous and request.previous.offered)
        or rows[0].state == "cant_do"
        or (when is None) != (rows[0].state == "missing")
        or (
            when
            and (
                schedule_clashes(when, plan.request)
                or said_schedule(when) != said_schedule(rows[0].text)
            )
        )
    ):
        return clarify(request, "The plan is unchanged. Which schedule should I replace?")
    if rows[0].text == BY_HAND_ROW:
        return clarify(request, "This plan is already set to run only when you start it.")
    change = composed_request(request.model_copy(update={"task": "Manual only"}))
    if change is None or change.changed != ("by_hand",):
        return clarify(request, "I couldn’t remove just the schedule. The plan is unchanged.")
    return change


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
            if problem := off_step(rendered.text):
                plan = request.facts.current_plan if request.facts else None
                current = f" {timing(plan)}" if plan else ""
                return clarify(request, f"{problem} The plan is unchanged.{current}")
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
        if "by_hand" in fields and when.note and "manual only" not in request.task.casefold():
            # A normalized trigger is not a verbatim quote.
            when = when.model_copy(update={"note": None})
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
