"""Read the same schedule phrases as a Planner card, keeping a missing am or pm open."""

import re
from typing import TypeIs

from agent_runtime.composed import DAY_NAMES, KEEPS_THE_REST
from agent_runtime.contract import DiscoveryPlan, DiscoveryReading, WatchDay, WatchlistScheduleFact
from agent_runtime.plan_answers import off_step
from agent_runtime.plan_suggestions import (
    checked_adjustment,
    hypothetical_time,
    only_timing,
    time_adjustment,
)
from agent_runtime.reading import schedule_phrases, when_said
from agent_runtime.schedule_names import DAY_NAMES as DAYS
from agent_runtime.task_state import TEAM_ZONE

_MANUAL = re.compile(
    r"\b(?:manual(?:ly)?|on[ -]demand|by hand|no (?:schedule|repeat)|ad hoc|"
    r"(?:only )?(?:when(?:ever)?|if) (?:we|i|you|someone) "
    r"(?:run|start|ask|trigger|want|need|click|press)(?: it)?|when asked)\b",
    re.I,
)
_WEEKLY = re.compile(r"\b(?:weekly|(?:once )?(?:a |each |every )week)\b", re.I)
_ZONE = re.compile(
    rf"{TEAM_ZONE.pattern}|\b(?:utc(?:[+-][0-9:]+)?|gmt|[ecmp][sd]t|ist|bst|cet|cest|"
    r"(?!(?:the|same|this|that|run|start) time\b)[a-z]+ time)\b",
    re.I,
)
_BARE = re.compile(
    r"(?<![:.])\b(?:at )?(?P<hour>1[0-2]|[1-9])(?:[:.](?P<minute>[0-5][0-9]))?"
    r"(?![0-9:]|\.[0-9]| ?[ap]\.?m)\b",
    re.I,
)
_HALF = re.compile(r"(?P<half>[ap])\.?m\.?(?: please)?", re.I)
_TIMING = re.compile(
    rf"\b(?:(?:{DAY_NAMES})s?|weekdays?|days?|daily|minutes?|hours?|weeks?|months?|years?|"
    r"hourly|monthly|weekly|fortnightly|weekends?|yearly|quarterly|mornings?|nights?|midnight|"
    r"noon|at [0-9]{1,2})\b|"
    r"\b[0-9]{1,2}(?::[0-9]{2}| ?[ap]m)\b",
    re.I,
)
_ONE_SCHEDULE = (
    "Choose one time and one day each week, every day or weekdays. You can also run it manually."
)
_FIVE_MINUTES = "Use a time on a five-minute interval, such as 09:05."


def _day(value: str) -> TypeIs[WatchDay]:
    return value in DAYS


def _team_zone(name: str, zone: str) -> bool:
    city = zone.split("/")[-1].replace("_", " ")
    return name.casefold() in (zone.casefold(), f"{city} time".casefold(), "team time") or (
        zone == "Asia/Singapore" and TEAM_ZONE.fullmatch(name) is not None
    )


def with_schedule(plan: DiscoveryPlan, zone: str) -> None:
    """Replace the checked trigger in a general task before it reaches the drafter."""
    if plan.day == "manual":
        timing = "Only run it manually."
    elif plan.day and plan.day != "weekly" and plan.at:
        timing = f"{DAYS[plan.day]} at {plan.at} {zone}."
    else:
        return
    # Remove the punctuation belonging to a standalone manual clause as well.
    task = re.sub(r"(?:^|(?<=[.!?;]))\s*manual only\s*[.;](?=\s|$)", " ", plan.request, flags=re.I)
    task = _MANUAL.sub("", task)
    task = task.replace(zone, "")
    for start, end in reversed(schedule_phrases(task)):
        if _TIMING.search(task[start:end]):
            task = task[:start] + " " + task[end:]
    task = re.sub(r"\b(?:only run it|run it|only)\s*(?=[.!,;]|$)", "", task, flags=re.I)
    task = re.sub(r"\s+([.,;])", r"\1", " ".join(task.split())).strip(" .,;")
    full = f"{task}. {timing}"
    if len(full) > 2000:
        plan.issues["schedule"] = "Shorten the request so the schedule fits with the other details."
    else:
        plan.request = full


def _prepared(words: str, plan: DiscoveryPlan) -> str:
    if plan.at:
        words = re.sub(
            rf"\b(?:change|move|switch) (?:it |that )?to ({DAY_NAMES}) at the same time\b",
            r"every \1",
            words,
            flags=re.I,
        )
    short = words.strip(" .!?")
    if plan.ambiguous_time and (half := _HALF.fullmatch(short)):
        return f"at {plan.ambiguous_time} {half['half']}m"
    if re.fullmatch(r"[0-9]{1,2}(?::[0-9]{2})?", short):
        return f"at {short}"
    words = re.sub(
        r"(?:^|\bat )([01][0-9]|2[0-3])([0-5][0-9])(?= *SGT\b|[.! ]*$)",
        r"at \1:\2",
        words,
        flags=re.I,
    )
    return re.sub(r"\bmidnight\b", "00:00", words, flags=re.I)


def schedule(plan: DiscoveryPlan, words: str, zone: str) -> str:
    """Keep the entered day on a clock correction and vice versa. Return other clauses."""
    words = _prepared(words, plan)
    zones = [m[0] for m in _ZONE.finditer(words)]
    words = _ZONE.sub("", words)
    manual = _MANUAL.search(words)
    words = _MANUAL.sub("", words)
    spans = schedule_phrases(words)
    times = " ".join(words[start:end] for start, end in spans)
    rest = words
    for start, end in reversed(spans):
        rest = rest[:start] + " " + rest[end:]
    if not (_TIMING.search(times) or _WEEKLY.search(times) or _BARE.fullmatch(times)):
        times, rest = "", words
    if not (manual or times or zones):
        return rest
    said = when_said(words)
    # The picker and an explicit HH:MM both use a two-digit, 24-hour clock.
    bare = [m for m in _BARE.finditer(times) if not (m["minute"] and len(m["hour"]) == 2)]
    if (manual and (times or zones)) or said.day_asked or len(bare) > 1:
        plan.issues["schedule"] = _ONE_SCHEDULE
        return rest
    if manual:
        plan.day, plan.at, plan.ambiguous_time = "manual", None, None
        plan.issues.pop("schedule", None)
        return rest
    if said.day and _day(said.day):
        plan.day = said.day
        plan.issues.pop("schedule", None)
    elif _WEEKLY.search(times):
        plan.day = "weekly"
        plan.issues.pop("schedule", None)
    if any(not _team_zone(name, zone) for name in zones):
        plan.at = plan.ambiguous_time = None
        plan.issues["schedule"] = f"The team uses {zone}. Give the time in that zone."
    elif said.time_asked or said.at or bare:
        if plan.day == "manual":
            plan.day = None
        plan.at = plan.ambiguous_time = None
        plan.issues.pop("schedule", None)
        if bare and not re.search(r"\b(?:morning|afternoon|evening)\b", times, re.I):
            hour, minute = bare[0]["hour"], bare[0]["minute"]
            if minute and int(minute) % 5:
                plan.issues["schedule"] = _FIVE_MINUTES
            elif len(re.findall(r"\b[0-9]+(?::[0-9]+)?", times)) == 1:
                plan.ambiguous_time = hour + (f":{minute}" if minute else "")
            else:
                plan.issues["schedule"] = _ONE_SCHEDULE
        elif said.at and int(said.at[-2:]) % 5 == 0:
            plan.at = said.at
        elif said.at:
            plan.issues["schedule"] = off_step(said.at) or _FIVE_MINUTES
        else:
            plan.issues["schedule"] = _ONE_SCHEDULE
    return rest


def review_schedule(
    plan: DiscoveryPlan, words: str, zone: str, *, preview_only: bool = False
) -> DiscoveryReading | None:
    """Use the current review for comparisons, offsets and previews, never the last preview."""
    short = words.rstrip(".!? ")
    preview = short if preview_only else hypothetical_time(short)
    change = time_adjustment(preview or words)
    value = preview
    if not preview and not change:
        # “No, Fridays. Keep everything else.” corrects a day without answering
        # the pending approval question.
        head, _, tail = short.partition(". ")
        if tail and not KEEPS_THE_REST.fullmatch(tail):
            return None
        value = re.sub(r"^(?:no|actually),\s+", "", head, flags=re.I)
        if value == short or not only_timing(value):
            return None

    def keep(message: str) -> DiscoveryReading:
        return DiscoveryReading(plan=plan, message=message, side=True)

    day = DAYS.get(plan.day or "")
    if not day or not plan.at or plan.ambiguous_time or "schedule" in plan.issues:
        if not change and not (preview and only_timing(preview)):
            return None
        return keep("The plan is unchanged. What day and exact time should I use?")

    current = f"The plan is set to run {day[0].lower() + day[1:]} at {plan.at} ({zone})."
    unclear = f"The plan is unchanged. {current} Give me just one day or time to change."
    if change:
        checked = checked_adjustment(change, (plan.day, plan.at), current)
        if isinstance(checked, str):
            return keep(checked)
        if checked is None:
            return keep(unclear)
        value = checked.words
    elif value and (bare := re.fullmatch(r"(?:at )?([1-9]|1[0-2])", value, re.I)):
        return keep(f"{current} Did you mean {bare[1]} am or {bare[1]} pm?")
    elif not value or not only_timing(value):
        return None

    proposed = plan.model_copy(deep=True)
    remaining = schedule(proposed, value, zone)
    if error := proposed.issues.get("schedule"):
        return keep(f"{error} The plan is unchanged. {current}")
    if remaining.strip(" ,.;!?") or not proposed.at or not proposed.day or not _day(proposed.day):
        return keep(unclear)
    if (proposed.day, proposed.at) == (plan.day, plan.at):
        return keep(f"That’s already the schedule. {current}")
    if proposed.kind == "general":
        with_schedule(proposed, zone)
        if error := proposed.issues.get("schedule"):
            return keep(f"{error} The plan is unchanged. {current}")
    if preview:
        when = f"{DAYS[proposed.day]} at {proposed.at}"
        return DiscoveryReading(
            plan=plan,
            side=True,
            message=(
                f"It would run {when[0].lower() + when[1:]}. "
                f"Your plan still says {day[0].lower() + day[1:]} at {plan.at} ({zone})."
            ),
            schedule_preview=WatchlistScheduleFact(day=proposed.day, at=proposed.at),
        )
    return DiscoveryReading(plan=proposed)
