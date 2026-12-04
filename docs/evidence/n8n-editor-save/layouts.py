"""Prints every layout the platform writes to n8n, as JSON, for editor_save.js."""

import json

from platform_api.builder.layout import (
    LayoutPlan,
    PlannedAgent,
    agent_cards,
    release_check,
    release_notice,
    slack_notice,
    watchlist,
)
from platform_api.orchestration import Day, Schedule

ZONE = "Asia/Singapore"


def plan(
    day: Day | None,
    at: str = "08:00",
    agents: tuple[PlannedAgent, ...] = (),
    ask_before_writes: bool = True,
) -> LayoutPlan:
    schedule = None if day is None else Schedule(day, at, ZONE)
    return LayoutPlan(
        "uc1",
        "Example",
        "https://portal.example",
        schedule,
        agents,
        "errors",
        ZONE,
        ask_before_writes,
    )


writer = PlannedAgent("card-1", "Ticket maker", [("Project", "MOCK")], True)
notice = slack_notice("Tell Slack", "C0123", "A new release is out.")
layouts = {
    "release check, every day at 8:00": release_check(plan("every_day"), "a/b", "MOCK"),
    "release check, every day at 0:00": release_check(plan("every_day", "00:00"), "a/b", "MOCK"),
    "release check, Sundays at 7:00": release_check(plan("sunday", "07:00"), "a/b", "MOCK"),
    "release check, weekdays at 9:15": release_check(plan("weekdays", "09:15"), "a/b", "MOCK"),
    "release check, Run now only": release_check(plan(None), "a/b", "MOCK"),
    "release notice to Slack": release_notice(plan("every_day"), "a/b", "MOCK", notice),
    "release check, no Ask an Approver step": release_check(
        plan("every_day", ask_before_writes=False), "a/b", "MOCK"
    ),
    "agent cards": agent_cards(plan("every_day", agents=(writer,))),
    "agent cards, no Ask an Approver step": agent_cards(
        plan("every_day", agents=(writer,), ask_before_writes=False)
    ),
    "watchlist": watchlist(plan("every_day")),
}
print(json.dumps(layouts))
