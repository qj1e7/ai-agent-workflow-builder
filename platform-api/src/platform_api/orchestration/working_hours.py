"""ADR 0024's waits count working hours only, Monday to Friday from 9am to 6pm, in the team's time
zone."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

DAY_STARTS, DAY_ENDS = 9, 18

EXPIRES_AFTER = timedelta(hours=2 * (DAY_ENDS - DAY_STARTS))
"""ADR 0024's default second wait, two working days."""


def after_working_time(start: datetime, wait: timedelta, zone: ZoneInfo) -> datetime:
    """The moment `wait` of working time has passed since `start`."""
    at, left = start.astimezone(zone), wait
    while True:
        if at.weekday() >= 5 or at.hour >= DAY_ENDS:
            at = _morning(at + timedelta(days=1))
            continue
        at = max(at, _morning(at))
        today = _evening(at) - at
        if left <= today:
            return (at + left).astimezone(start.tzinfo)
        left -= today
        at = _morning(at + timedelta(days=1))


def before_working_time(end: datetime, wait: timedelta, zone: ZoneInfo) -> datetime:
    """The moment after which `wait` of working time is left before `end`."""
    at, left = end.astimezone(zone), wait
    while True:
        if at.weekday() >= 5 or at <= _morning(at):
            at = _evening(at - timedelta(days=1))
            continue
        at = min(at, _evening(at))
        today = at - _morning(at)
        if left <= today:
            return (at - left).astimezone(end.tzinfo)
        left -= today
        at = _evening(at - timedelta(days=1))


def next_working_moment(at: datetime, zone: ZoneInfo) -> datetime:
    """`at` itself in working hours, else when they next begin."""
    return after_working_time(at, timedelta(), zone)


def in_working_hours(at: datetime, zone: ZoneInfo) -> bool:
    return next_working_moment(at, zone) == at


def _evening(day: datetime) -> datetime:
    return day.replace(hour=DAY_ENDS, minute=0, second=0, microsecond=0)


def _morning(day: datetime) -> datetime:
    return day.replace(hour=DAY_STARTS, minute=0, second=0, microsecond=0)
