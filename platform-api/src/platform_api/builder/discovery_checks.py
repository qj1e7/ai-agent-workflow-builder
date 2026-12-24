"""One checked plan drives the question, the review and the inactive draft (ADR 0086).

The reader supplies tentative facts. Only this layer decides enough is known.
In particular a result from GitHub search isn't a repository selection and a
channel post isn't an approval notice.
"""

import re
from dataclasses import dataclass

from platform_api.builder.layout import PROJECT_INPUT
from platform_api.builder.models import AgentChoice, CreateAgentUseCase, ScheduleIn
from platform_api.builder.planner import DiscoveryChoice, DiscoveryFact, SimilarWorkflow
from platform_api.orchestration import (
    REPO_INPUT,
    VERSION_CHECKER_ID,
    ApprovalChoice,
    DiscoveryPlan,
    parse_at,
)
from platform_api.wire import WireModel


class Bindings(WireModel):
    """Only material dependencies. A different search ordering doesn't revoke a review."""

    zone: str
    name: str
    deployment: ApprovalChoice
    repository: str | None = None
    repository_id: int | None = None
    matched: bool = False
    project: str | None = None
    project_name: str | None = None
    agent_version: int | None = None
    similar: SimilarWorkflow | None = None


@dataclass(frozen=True)
class Gap:
    field: str
    question: str
    why: str
    blocked: bool = False


@dataclass(frozen=True)
class Checked:
    bound: Bindings
    problem: Gap | None = None
    repositories: tuple[DiscoveryChoice, ...] = ()
    projects: tuple[DiscoveryChoice, ...] = ()


def _timing(plan: DiscoveryPlan, zone: str) -> Gap | None:
    why = f"The team uses {zone}. Scheduled runs start at five-minute intervals."
    if plan.day == "manual":
        if plan.kind == "reminder":
            return Gap("schedule", "What day and time should the reminder repeat?", why)
        return None
    if plan.day == "weekly":
        return Gap("schedule", "Which day of the week should it run?", why)
    if plan.ambiguous_time:
        hour = plan.ambiguous_time
        return Gap("half", f"Did you mean {hour} am or {hour} pm?", why)
    if not plan.day:
        if plan.at:
            return Gap("schedule", f"Which days should it run at {plan.at}?", why)
        if plan.kind == "reminder":
            return Gap("schedule", "When should I schedule the reminder?", why)
        return Gap("schedule", "When should it run, or would you prefer to run it manually?", why)
    if not plan.at:
        return Gap("schedule", f"What time should it run in {zone}?", why)
    if parse_at(plan.at) is None:
        return Gap(
            "schedule", f"Which five-minute time should I use instead of {plan.at}?", why, True
        )
    return None


def _literal(text: str, limit: int) -> bool:
    # The reminder template takes plain Jira fields. The runtime also checks the
    # exact grammar and rejects a second instruction in a title or description.
    return len(text) <= limit and re.fullmatch(r"[\w][\w \-–—,:&'’()/+!#]*", text) is not None


def _reminder(plan: DiscoveryPlan, bound: Bindings) -> Gap | None:
    if bound.zone != "Asia/Singapore":
        return Gap(
            "connection",
            "The reminder template uses Singapore time. Would you like to pause this plan?",
            "I can’t silently change the time zone of a recurring reminder.",
            True,
        )
    if not plan.title or not _literal(plan.title, 60):
        return Gap(
            "title",
            "What short title should the reminder ticket have?",
            "Each run creates one new ticket. Use plain text up to 60 characters.",
            bool(plan.title),
        )
    if plan.details and not _literal(plan.details, 200):
        return Gap(
            "details",
            "Could you give me a plain description of up to 200 characters?",
            "The same description goes in each reminder ticket.",
            True,
        )
    return None


def next_gap(plan: DiscoveryPlan, checked: Checked, allow_notice: bool) -> Gap | None:
    """Return one decision that changes what we need next. None permits review."""

    bound = checked.bound
    if checked.problem and checked.problem.field == "route":
        return checked.problem
    if plan.issues:
        field, words = next(iter(plan.issues.items()))
        if field in {"extra", "unread", "filter"}:
            return Gap(
                field,
                f"{words} Can you clarify that part or say “leave that out”?",
                "I won’t create a draft that silently leaves part of your request out.",
                True,
            )
        return Gap(
            field,
            words if words.endswith("?") else f"{words} What should I change?",
            "I’ll keep the rest of the plan while we resolve this part.",
            True,
        )
    if plan.no_jira and (plan.outcome in {"ticket", "both"} or plan.kind == "reminder"):
        return Gap(
            "conflict",
            "You asked for a ticket and also ruled out Jira. Which instruction should I keep?",
            "The ticket would write to Jira.",
            True,
        )
    if plan.no_teams and plan.outcome in {"notify", "both"}:
        return Gap(
            "conflict",
            "You ruled out Teams posts. What should happen instead of a channel update?",
            "Permission for an approval notice never covers a release announcement.",
            True,
        )
    if checked.problem:
        return checked.problem
    if plan.kind == "release":
        if not plan.subject or not bound.repository or not bound.repository_id:
            return Gap(
                "source",
                "Which GitHub repository should I check?",
                "Give me its owner/name or choose a match. A search result alone can be ambiguous.",
                bool(plan.subject),
            )
        if plan.outcome is None:
            return Gap(
                "outcome",
                "What should happen when there’s a new release?",
                "Watching for releases tells me what to check. I still need to know what to do.",
            )
        if plan.outcome != "ticket":
            return Gap(
                "outcome",
                "I can check for a newer release and create a Jira ticket. "
                "I can’t guarantee that channel update here. How would you like to proceed?",
                "An update alone needs a reliable comparison history. A combined update needs "
                "a confirmed ticket before posting. I won’t leave out either requirement.",
                True,
            )
        if bound.agent_version is None:
            return Gap(
                "connection",
                "I can’t verify the Version checker. Can you try again after it’s available?",
                "This draft needs the saved Version checker.",
                True,
            )
    if (plan.kind != "general" or plan.project) and (
        not plan.project or bound.project != plan.project
    ):
        question = (
            f"I can’t verify {plan.project} as a writable project. Which project should I use?"
            if plan.project
            else "Which Jira project should receive the ticket?"
        )
        return Gap(
            "project",
            question,
            "Only projects available to this workflow can receive tickets.",
            bool(plan.project),
        )
    if plan.kind == "reminder" and (gap := _reminder(plan, bound)):
        return gap
    if plan.kind != "general" and plan.ask is None:
        return Gap(
            "approval",
            "Should each run ask an Approver before creating the ticket?",
            "This step waits for approval each time. Approval to go live is a separate decision.",
        )
    if gap := _timing(plan, bound.zone):
        return gap
    # An exception applies to this exact plan. Ask for it last so that replying
    # to another required question cannot immediately invalidate it.
    if plan.ask and plan.no_teams and not allow_notice:
        return Gap(
            "notice",
            "Approvals send a Teams notice. Can I allow just that notice for this plan?",
            "Use the notice control to make a one-plan exception. A typed yes changes nothing. "
            "No release update will be posted.",
            True,
        )
    return None


def _day(day: str) -> str:
    return {"every_day": "day", "weekdays": "weekday"}.get(day, day.capitalize())


def _when(plan: DiscoveryPlan, zone: str) -> str:
    if plan.day == "manual":
        return "Only when I run it manually"
    day = plan.day
    words = "Weekly" if day == "weekly" else f"Every {_day(day)}" if day else ""
    if plan.ambiguous_time:
        words += f" at {plan.ambiguous_time} (am or pm still needed)"
    elif plan.at:
        words += f" at {plan.at}"
    return f"{words.strip()} · {zone}" if words else ""


def schedule_update(previous: DiscoveryPlan, plan: DiscoveryPlan, zone: str) -> str | None:
    """Acknowledge a checked schedule in the plan without claiming anything is live."""
    if (
        (previous.day, previous.at) == (plan.day, plan.at)
        or "schedule" in plan.issues
        or _timing(plan, zone)
    ):
        return None
    if plan.day == "manual":
        return "I’ve switched the plan to manual runs."
    if plan.day and plan.at:
        return f"I’ve set the plan to run every {_day(plan.day)} at {plan.at} ({zone})."
    return None


def summary(plan: DiscoveryPlan, bound: Bindings) -> str:
    """A readable recap of the exact review, even with its details panel closed."""
    if plan.kind == "general":
        return (
            "I’ll ask the drafter to prepare the steps for your request. "
            "You can check them and fill in any missing settings before going live."
        )
    timing = (
        "When you run it"
        if plan.day == "manual"
        else _when(plan, bound.zone).replace(" · ", " in ")
    )
    step = "after an Approver agrees" if plan.ask else "without asking for approval on each run"
    if plan.kind == "reminder":
        return (
            f"{timing}, the workflow would create one ticket called “{plan.title}” "
            f"in {bound.project} {step}."
        )
    result = (
        "If it finds a newer release, an Approver must agree before it creates a ticket."
        if plan.ask
        else "If it finds a newer release, it creates a ticket without asking for approval."
    )
    return (
        f"{timing}, the workflow would compare the latest release of {bound.repository} "
        f"with tickets in {bound.project}. {result}"
    )


def facts(plan: DiscoveryPlan, bound: Bindings, allow_notice: bool) -> list[DiscoveryFact]:
    """The review is a projection, never a second editable copy of the plan."""
    rows: list[DiscoveryFact] = []

    def add(field: str, label: str, value: str, note: str | None = None) -> None:
        rows.append(DiscoveryFact(field=field, label=label, value=value, note=note))

    if plan.kind == "general":
        add("request", "Request", plan.request)
        add(
            "limits",
            "After drafting",
            "Check the generated steps, settings and permissions before use.",
            "The drafter may need more details or be unable to build some steps.",
        )
    if plan.kind == "release" and plan.subject:
        if bound.repository and bound.repository_id:
            source = f"Matched from “{plan.subject}”" if bound.matched else "Verified on GitHub"
            add("source", "Latest release on GitHub", bound.repository, source)
        else:
            add("source", "Requested", plan.subject, "Repository still to confirm")
    if plan.kind == "reminder":
        add("outcome", "Action", "Create one new Jira ticket per run", "No ticket search")
        if plan.title:
            add("title", "Ticket title", plan.title)
        if plan.details:
            add("details", "Description", plan.details)
    elif plan.outcome:
        actions = {
            "ticket": "Create a Jira ticket for a newer release",
            "both": "Create a Jira ticket and post a release update",
            "notify": "Post a release update",
        }
        add("outcome", "Action" if plan.outcome == "ticket" else "Requested", actions[plan.outcome])
    if plan.project:
        if bound.project == plan.project:
            name = bound.project_name
            phrase = f"{plan.project} · {name}" if name and name != plan.project else plan.project
            add("project", "Jira project", phrase, "Available for ticket creation")
        else:
            add("project", "Requested project", plan.project, "Still to verify")
    if plan.kind == "release" and plan.outcome == "ticket":
        add("quiet", "Otherwise", "No newer release means no ticket")
    if when := _when(plan, bound.zone):
        add("schedule", "When", when, None if plan.day == "manual" else "Team time zone")
    if plan.ask is not None:
        value = (
            "Notify an Approver in Teams and wait for approval before each ticket"
            if plan.ask
            else "Create the ticket without a separate approval step on each run"
        )
        add("approval", "Run approval", value)
    if plan.no_teams:
        add(
            "notice",
            "Teams",
            "No posts except the approval notice for this plan"
            if allow_notice
            else "No Teams posts",
            "Deployment notices follow your team’s separate approval settings.",
        )
    if plan.no_jira:
        add("no_jira", "Limit", "No Jira tickets")
    for issue, words in plan.issues.items():
        add(f"issue_{issue}", "Unresolved", words)
    return rows


def recap(plan: DiscoveryPlan, checked: Checked, allow_notice: bool) -> str:
    """Repeat only the details we actually have. A partial plan is not a draft."""
    if plan.kind == "general":
        return f"Here’s the request so far. “{plan.request}” No draft has been created."
    gap = next_gap(plan, checked, allow_notice)
    # A notice exception is the last question. By then the project, source,
    # schedule and action have all been checked, so the review summary is safe.
    if gap is None or gap.field == "notice":
        parts = [summary(plan, checked.bound)]
    else:
        parts = _partial(plan, checked.bound)
    if plan.no_teams:
        parts.append(
            "Only the approval notice can go to Teams." if allow_notice else "No Teams posts."
        )
    if plan.no_jira:
        parts.append("You ruled out Jira tickets.")
    return " ".join(parts) or "I still need a few details before I can describe the plan."


def _partial(plan: DiscoveryPlan, bound: Bindings) -> list[str]:
    parts: list[str] = []
    if plan.kind == "release":
        if bound.repository:
            parts.append(f"You want to check {bound.repository} for new releases.")
        elif plan.subject:
            parts.append(f"You mentioned {plan.subject}. I still need to confirm the repository.")
        if plan.outcome == "ticket":
            parts.append("You want a Jira ticket only when there’s a newer release.")
        elif plan.outcome:
            parts.append("The requested channel update is still unresolved.")
    else:
        title = f" called “{plan.title}”" if plan.title else ""
        parts.append(f"You want a Jira reminder ticket{title} on each run.")
    if bound.project:
        parts.append(f"The Jira project is {bound.project}.")
    elif plan.project:
        parts.append(f"I still need to verify the Jira project {plan.project}.")
    if plan.ask is True:
        parts.append("You asked for approval before each ticket.")
    elif plan.ask is False:
        parts.append("You opted out of approval on each run.")
    if plan.day == "manual":
        parts.append("You’d start it manually.")
    elif when := _when(plan, bound.zone):
        timing = when.replace(" · ", " in ")
        parts.append(f"It would run {timing[0].lower() + timing[1:]}.")
    return parts


def draft_body(plan: DiscoveryPlan, bound: Bindings) -> CreateAgentUseCase:
    """Use the existing Version checker. No generated card or caller-provided inputs."""
    if (
        plan.kind != "release"
        or plan.outcome != "ticket"
        or plan.ask is None
        or not bound.repository
        or not bound.repository_id
        or not bound.project
        or plan.project != bound.project
        or plan.day in (None, "weekly")
    ):
        raise ValueError("Incomplete release check")
    schedule = None
    if plan.day != "manual":
        if not plan.at:
            raise ValueError("Incomplete schedule")
        schedule = ScheduleIn(day=plan.day, at=plan.at)
    values = {REPO_INPUT: bound.repository, PROJECT_INPUT: bound.project}
    approval = "Ask an Approver first." if plan.ask else "No per-ticket approval step."
    return CreateAgentUseCase(
        name=bound.name,
        instruction=(
            f"Check {bound.repository} for a release newer than the tickets in {bound.project}. "
            f"Create a ticket there only for a newer release. {approval} {_when(plan, bound.zone)}."
        ),
        agents=[AgentChoice(card_id=VERSION_CHECKER_ID, values=values)],
        schedule=schedule,
        ask_before_writes=plan.ask,
    )


def draft_words(plan: DiscoveryPlan, bound: Bindings) -> str:
    """Only an endorsed request reaches the drafter. Keep the reminder's literal grammar
    aligned with agent_runtime.reminders.reminder_fields, including its approved step."""
    if plan.kind == "general":
        return plan.request
    if (
        plan.kind != "reminder"
        or not plan.day
        or not plan.at
        or not bound.project
        or plan.ask is None
        or not plan.title
        or _reminder(plan, bound)
        or _timing(plan, bound.zone)
    ):
        raise ValueError("Incomplete reminder")
    details = f" Details: {plan.details}." if plan.details else ""
    approval = "Ask an Approver before creating it" if plan.ask else "No need to ask anyone"
    return (
        f"Every {_day(plan.day)} at {plan.at} Singapore time, "
        f"create one reminder ticket in Jira project {bound.project}. "
        f"Call it {plan.title}.{details} {approval}."
    )
