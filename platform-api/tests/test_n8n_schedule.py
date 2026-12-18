"""When n8n's Schedule Trigger fires, against n8n's own answers in the P7 golden table, made with
n8n 2.42.6's code and its `cron` library (ENGINE-PLAN 2.4, P7 Q12)."""

import json
import time as clock
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from platform_api.builder.cards import VERSION_CHECKER_ID
from platform_api.builder.layout import LayoutPlan, PlannedAgent, lay_out
from platform_api.orchestration import Schedule
from platform_api.orchestration.n8n_schedule import (
    cron_expression,
    interval_problem,
    missed_runs,
    next_fire,
    next_run,
)
from tests.support import FIXTURES, REPO

COPY = FIXTURES.parent / "n8n" / "cron_table.json"
"""n8n's own answers, copied from P7's evidence into contracts/, which the test image has."""
EVIDENCE = REPO / "docs" / "evidence" / "prototypes" / "p7-n8n-engine-facts" / "cron_table.json"
TABLE = json.loads(COPY.read_text())
ROWS: list[dict[str, Any]] = TABLE["rows"]
SINGAPORE = ZoneInfo("Asia/Singapore")
FRIDAY_0830 = datetime(2026, 11, 13, 8, 30, tzinfo=SINGAPORE)
DAILY_8 = {"field": "days", "triggerAtHour": 8, "triggerAtMinute": 0}
MONDAY_9 = {"field": "weeks", "triggerAtDay": [1], "triggerAtHour": 9, "triggerAtMinute": 0}
EVERY_2_DAYS = {"field": "days", "daysInterval": 2, "triggerAtHour": 8, "triggerAtMinute": 0}


@pytest.mark.skipif(not EVIDENCE.exists(), reason="the test image holds contracts/, not docs/")
def test_the_table_is_p7_s_own_evidence_unchanged():
    assert json.loads(EVIDENCE.read_text()) == TABLE


def labelled(rows: list[dict[str, Any]]) -> Any:
    return pytest.mark.parametrize("row", rows, ids=[row["label"] for row in rows])


def trigger(node_id: str, *intervals: dict[str, Any], disabled: bool = False) -> dict[str, Any]:
    return {
        "id": node_id,
        "name": f"Schedule {node_id}",
        "type": "n8n-nodes-base.scheduleTrigger",
        "typeVersion": 1.2,
        "disabled": disabled,
        "parameters": {"rule": {"interval": list(intervals)}},
    }


def workflow(*nodes: dict[str, Any], timezone: str | None = "Asia/Singapore") -> dict[str, Any]:
    settings = {} if timezone is None else {"timezone": timezone}
    return {"name": "Check", "nodes": list(nodes), "connections": {}, "settings": settings}


@labelled(ROWS)
def test_each_rule_gives_n8n_s_own_cron_expression(row: dict[str, Any]) -> None:
    assert cron_expression(row["interval"], TABLE["node_key"]) == row["expression"]


@labelled(ROWS)
def test_each_expression_fires_when_n8n_s_cron_library_fires_it(row: dict[str, Any]) -> None:
    after = datetime.fromisoformat(TABLE["from"])
    fires: list[datetime] = []
    for _ in row["next_utc"]:
        after = next_fire(row["expression"], after, ZoneInfo(TABLE["tz"]))
        fires.append(after)
    assert fires == [datetime.fromisoformat(fire) for fire in row["next_utc"]]


@labelled([row for row in ROWS if row["recurrence_filter"]])
def test_a_rule_n8n_filters_by_state_it_keeps_cannot_be_shown(row: dict[str, Any]) -> None:
    assert interval_problem(row["interval"]) is not None


@pytest.mark.parametrize(
    "interval",
    [
        DAILY_8,
        MONDAY_9,
        {"field": "hours", "hoursInterval": 6, "triggerAtMinute": 15},
        {"field": "minutes", "minutesInterval": 15},
        {"field": "minutes"},
        {
            "field": "months",
            "monthsInterval": 3,
            "triggerAtDayOfMonth": 1,
            "triggerAtHour": 9,
            "triggerAtMinute": 0,
        },
        {"field": "cronExpression", "expression": "0 30 7 * * 1-5"},
        {"field": "cronExpression", "expression": "30 7 * * 1-5"},
    ],
)
def test_a_rule_the_cron_alone_spaces_can_be_shown(interval: dict[str, Any]) -> None:
    assert interval_problem(interval) is None


@pytest.mark.parametrize(
    ("expression", "fires"),
    [
        ("0 0 9-17/4 * * *", [(13, 9), (13, 13), (13, 17), (14, 9)]),
        ("0 0 9 1 * 1", [(16, 9), (23, 9), (30, 9), (1, 9)]),
        ("0 0 9 1 * *", [(1, 9), (1, 9)]),
        ("0 0 9 * * 7", [(15, 9), (22, 9)]),
        ("0 9 * * 1", [(16, 9), (23, 9)]),
    ],
    ids=["a range with a step", "either day field", "day of month", "7 is Sunday", "five fields"],
)
def test_a_cron_expression_fires_on_the_days_and_hours_it_names(
    expression: str, fires: list[tuple[int, int]]
) -> None:
    after = FRIDAY_0830
    found: list[tuple[int, int]] = []
    for _ in fires:
        after = next_fire(expression, after, SINGAPORE)
        found.append((after.day, after.hour))
    assert found == fires


@pytest.mark.parametrize("expression", ["every weekday", "0 0 9 * * * *", "0 0 24 * * *"])
def test_an_expression_that_cannot_be_read_raises(expression: str) -> None:
    with pytest.raises(ValueError):
        next_fire(expression, FRIDAY_0830, SINGAPORE)
    assert interval_problem({"field": "cronExpression", "expression": expression}) is not None


def test_an_expression_that_never_fires_raises_and_cannot_be_shown() -> None:
    with pytest.raises(ValueError):
        next_fire("0 0 9 30 2 *", FRIDAY_0830, SINGAPORE)
    assert interval_problem({"field": "cronExpression", "expression": "0 0 9 30 2 *"}) is not None


def test_the_next_run_is_the_earliest_of_its_schedules() -> None:
    document = workflow(trigger("monday", MONDAY_9), trigger("daily", DAILY_8))
    run = next_run(document, "wfCheck01", FRIDAY_0830, SINGAPORE.key)
    assert run is not None
    assert run.replace(second=0) == datetime(2026, 11, 14, 8, 0, tzinfo=SINGAPORE)


def test_a_disabled_schedule_does_not_count() -> None:
    document = workflow(trigger("monday", MONDAY_9), trigger("daily", DAILY_8, disabled=True))
    run = next_run(document, "wfCheck01", FRIDAY_0830, SINGAPORE.key)
    assert run is not None
    assert run.replace(second=0) == datetime(2026, 11, 16, 9, 0, tzinfo=SINGAPORE)


def test_a_workflow_with_no_schedule_has_no_next_run() -> None:
    start = {"id": "s", "name": "Start", "type": "CUSTOM.wabStartFromPortal", "parameters": {}}
    assert next_run(workflow(start), "wfCheck01", FRIDAY_0830, SINGAPORE.key) is None
    off = workflow(trigger("off", DAILY_8, disabled=True))
    assert next_run(off, "wf", FRIDAY_0830, SINGAPORE.key) is None


def test_one_rule_the_portal_cannot_show_hides_the_next_run() -> None:
    document = workflow(trigger("monday", MONDAY_9), trigger("daily", DAILY_8, EVERY_2_DAYS))
    assert next_run(document, "wfCheck01", FRIDAY_0830, SINGAPORE.key) is None


@pytest.mark.parametrize("unset", [None, "DEFAULT"])
def test_the_next_run_is_on_the_workflow_s_clock_and_the_team_s_when_it_has_none(
    unset: str | None,
) -> None:
    daily = trigger("daily", DAILY_8)
    utc = next_run(workflow(daily, timezone="UTC"), "wf", FRIDAY_0830, SINGAPORE.key)
    team = next_run(workflow(daily, timezone=unset), "wf", FRIDAY_0830, SINGAPORE.key)
    london = next_run(workflow(daily, timezone=unset), "wf", FRIDAY_0830, "Europe/London")
    assert utc is not None and team is not None and london is not None
    assert utc.replace(second=0) == datetime.fromisoformat("2026-11-13T08:00:00+00:00")
    assert team.replace(second=0) == datetime(2026, 11, 14, 8, 0, tzinfo=SINGAPORE)
    london_8 = datetime(2026, 11, 13, 8, 0, tzinfo=ZoneInfo("Europe/London"))
    assert london.replace(second=0) == london_8, "8:30 in Singapore is 0:30 in London"


N8N_SECOND = 41
"""The second n8n adds for node key "w1:n1", as its own code gave it in
docs/evidence/prototypes/p7-n8n-engine-facts/q12b_schedule_defaults.txt."""


@pytest.mark.parametrize(
    ("parameters", "fires"),
    [
        ({"rule": {"interval": [{"triggerAtHour": 3}]}}, datetime(2026, 11, 14, 3, 0, N8N_SECOND)),
        ({"rule": {"interval": [{}]}}, datetime(2026, 11, 14, 0, 0, N8N_SECOND)),
        ({}, datetime(2026, 11, 14, 0, 0, N8N_SECOND)),
        (
            {"rule": {"interval": [{"field": "weeks", "triggerAtHour": 9}]}},
            datetime(2026, 11, 15, 9, 0, N8N_SECOND),
        ),
        ({"rule": {"interval": [{"field": "months"}]}}, datetime(2026, 12, 1, 0, 0, N8N_SECOND)),
    ],
    ids=["3:00, minute left", "nothing changed", "no rule saved", "weeks, day left", "months"],
)
def test_a_time_n8n_s_editor_shows_and_does_not_save_runs_at_n8n_s_default(
    parameters: dict[str, Any], fires: datetime
) -> None:
    """n8n's editor shows each part of a rule at its default and saves only what a person
    changed. n8n 2.42.6 fills the rest in as it loads the workflow, before it makes the cron:
    "41 0 3 * * *" for the first case and this node key, as n8n's own code answered."""
    node = {"id": "n1", "name": "Schedule Trigger", "type": "n8n-nodes-base.scheduleTrigger"}
    document = workflow({**node, "typeVersion": 1.3, "parameters": parameters})
    run = next_run(document, "w1", FRIDAY_0830, SINGAPORE.key)
    assert run == fires.replace(tzinfo=SINGAPORE)


@pytest.mark.parametrize(
    "parameters",
    [
        {"rule": {"interval": [{"triggerAtHour": 3, "triggerAtMinute": None}]}},
        {"rule": {}},
        {"rule": {"interval": [None]}},
        {"rule": {"interval": [5]}},
    ],
    ids=[
        "a minute saved as null",
        "a rule saved with no interval",
        "an entry saved as null",
        "an entry that is not an object",
    ],
)
def test_a_part_n8n_does_not_fill_in_is_one_n8n_picks_so_no_run_is_shown(
    parameters: dict[str, Any],
) -> None:
    node = {"id": "n1", "name": "Schedule Trigger", "type": "n8n-nodes-base.scheduleTrigger"}
    document = workflow({**node, "parameters": parameters})
    assert next_run(document, "w1", FRIDAY_0830, SINGAPORE.key) is None


def test_a_laid_out_release_check_runs_next_monday_at_9_on_its_hidden_second() -> None:
    checker = PlannedAgent(
        VERSION_CHECKER_ID,
        "Version checker",
        (("GitHub repository", "langchain-ai/langgraph"), ("Jira project", "MOCK")),
        writes=True,
    )
    plan = LayoutPlan(
        "uc_01JB8RELEASE",
        "LangGraph release check",
        "https://portal.example/workflows/uc_01JB8RELEASE",
        Schedule("monday", "09:00", SINGAPORE.key),
        (checker,),
        "wfErrorReporter01",
        SINGAPORE.key,
    )
    document = lay_out(plan)
    schedule = next(n for n in document["nodes"] if n["type"] == "n8n-nodes-base.scheduleTrigger")
    interval = schedule["parameters"]["rule"]["interval"][0]
    second = int(cron_expression(interval, f"wfRelease01:{schedule['id']}").split()[0])
    run = next_run(document, "wfRelease01", FRIDAY_0830, SINGAPORE.key)
    assert run == datetime(2026, 11, 16, 9, 0, second, tzinfo=SINGAPORE)


@pytest.mark.parametrize(
    ("interval", "fires"),
    [
        (
            {"field": "weeks", "triggerAtDay": None, "triggerAtHour": 9, "triggerAtMinute": 0},
            datetime(2026, 11, 15, 9, 0, N8N_SECOND),
        ),
        (
            {"field": "days", "daysInterval": None, "triggerAtHour": 9, "triggerAtMinute": 0},
            datetime(2026, 11, 13, 9, 0, N8N_SECOND),
        ),
    ],
    ids=["a day of the week saved as null", "days apart saved as null"],
)
def test_a_part_n8n_sets_to_its_default_when_saved_as_null_runs_at_that_default(
    interval: dict[str, Any], fires: datetime
) -> None:
    node = {"id": "n1", "name": "Schedule Trigger", "type": "n8n-nodes-base.scheduleTrigger"}
    document = workflow({**node, "parameters": {"rule": {"interval": [interval]}}})
    assert next_run(document, "w1", FRIDAY_0830, SINGAPORE.key) == fires.replace(tzinfo=SINGAPORE)


DAILY_9 = workflow(trigger("daily", {"field": "days", "triggerAtHour": 9, "triggerAtMinute": 0}))
WEDNESDAY_8 = datetime(2026, 12, 16, 8, 0, tzinfo=SINGAPORE)
FRIDAY_NOON = datetime(2026, 12, 18, 12, 0, tzinfo=SINGAPORE)


def fires_at(document: dict[str, Any], after: datetime, count: int) -> list[datetime]:
    fires: list[datetime] = []
    while len(fires) < count:
        fire = next_run(document, "wf", fires[-1] if fires else after, SINGAPORE.key)
        assert fire is not None
        fires.append(fire)
    return fires


def missed(
    started: list[datetime],
    on_since: datetime = WEDNESDAY_8,
    now: datetime = FRIDAY_NOON,
    document: dict[str, Any] = DAILY_9,
) -> list[tuple[int, int, int]]:
    """Each missed run as (day, hour, minute) in Singapore, so n8n's hidden second stays out."""
    return [
        (m.astimezone(SINGAPORE).day, m.astimezone(SINGAPORE).hour, m.minute)
        for m in missed_runs(document, "wf", SINGAPORE.key, on_since, now, started)
    ]


def test_each_time_its_schedule_started_no_run_is_a_missed_run() -> None:
    wednesday, thursday, friday = fires_at(DAILY_9, WEDNESDAY_8, 3)
    assert missed([wednesday + timedelta(seconds=2)]) == [(17, 9, 0), (18, 9, 0)]
    assert missed([wednesday, thursday, friday]) == []


def test_a_run_a_little_late_still_counts_and_a_time_just_past_is_not_missed_yet() -> None:
    wednesday, thursday, friday = fires_at(DAILY_9, WEDNESDAY_8, 3)
    late = [wednesday, thursday + timedelta(minutes=10), friday]
    assert missed(late) == []
    assert missed([wednesday, thursday + timedelta(hours=2), friday]) == [(17, 9, 0)]
    assert missed([wednesday, thursday], now=friday + timedelta(minutes=5)) == []


def test_nothing_before_it_was_last_turned_on_is_missed() -> None:
    _, _, friday = fires_at(DAILY_9, WEDNESDAY_8, 3)
    resumed = datetime(2026, 12, 18, 8, 0, tzinfo=SINGAPORE)
    assert missed([], on_since=resumed) == [(18, 9, 0)]
    assert missed([friday], on_since=resumed) == []


def test_only_the_last_week_is_looked_at() -> None:
    long_ago = FRIDAY_NOON - timedelta(days=40)
    assert len(missed([], on_since=long_ago)) == 7


def test_a_schedule_the_portal_cannot_show_has_no_missed_runs() -> None:
    every_2_days = workflow(trigger("daily", DAILY_8, EVERY_2_DAYS))
    assert missed([], document=every_2_days) == []
    start = {"id": "s", "name": "Start", "type": "CUSTOM.wabStartFromPortal", "parameters": {}}
    assert missed([], document=workflow(start)) == []


def test_a_schedule_that_runs_each_minute_is_looked_at_only_over_its_newest_runs() -> None:
    each_minute = workflow(trigger("m", {"field": "minutes", "minutesInterval": 1}))
    began = clock.perf_counter()
    found = missed_runs(each_minute, "wf", SINGAPORE.key, WEDNESDAY_8, FRIDAY_NOON, [])
    assert clock.perf_counter() - began < 1
    assert 0 < len(found) < 1000
    assert FRIDAY_NOON - found[-1] < timedelta(minutes=20), "the newest are the ones looked at"
