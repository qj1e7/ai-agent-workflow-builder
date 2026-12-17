"""When a waiting step's reminders go (ADR 0076, section 1). November 2026, Singapore time: the 2nd
is a Monday."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from platform_api.orchestration.reminders import reminder_times
from platform_api.orchestration.working_hours import (
    EXPIRES_AFTER,
    after_working_time,
    before_working_time,
    in_working_hours,
)
from platform_api.shared import TEAM_TIME_ZONE

SG = TEAM_TIME_ZONE


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=SG)


def asked(when: datetime) -> dict[str, datetime]:
    """The reminders of a request with one Approver, sent at `when`."""
    return dict(reminder_times(when, after_working_time(when, EXPIRES_AFTER, SG), SG))


@pytest.mark.parametrize(
    ("sent", "first", "last"),
    [
        pytest.param(at(2, 10), at(2, 14), at(3, 15), id="the-adr-s-example"),
        pytest.param(at(2, 16), at(3, 11), at(4, 12), id="first-the-next-morning"),
        pytest.param(at(5, 16), at(6, 11), at(9, 12), id="last-after-the-weekend"),
        pytest.param(at(6, 16), at(9, 11), at(10, 12), id="both-after-the-weekend"),
        pytest.param(at(7, 12), at(9, 13), at(10, 14), id="sent-on-saturday"),
        pytest.param(at(2, 22), at(3, 13), at(4, 14), id="sent-at-night"),
        pytest.param(at(2, 14), at(3, 9), at(4, 10), id="four-hours-end-as-the-day-does"),
    ],
)
def test_a_request_is_reminded_after_four_working_hours_and_four_before_it_ends(
    sent: datetime, first: datetime, last: datetime
):
    assert asked(sent) == {"first": first, "last": last}


SENT, ENDS = at(2, 10), at(4, 10)
"""A request for two Approvers, sent on Monday at 10:00. Its last reminder is Tuesday at 15:00."""


@pytest.mark.parametrize(
    ("second_began", "moments"),
    [
        pytest.param(at(2, 11), {"first": at(2, 15), "last": at(3, 15)}, id="one-hour-in"),
        pytest.param(at(3, 10), {"first": at(3, 14), "last": at(3, 15)}, id="first-just-before"),
        pytest.param(at(3, 11), {"first": at(3, 15)}, id="both-at-the-same-moment"),
        pytest.param(at(3, 14), {"first": at(4, 9)}, id="first-after-the-last-s-moment"),
        pytest.param(at(3, 14, 59), {"first": at(4, 9, 59)}, id="first-a-minute-before-the-end"),
        pytest.param(at(3, 15), {}, id="four-hours-left"),
        pytest.param(at(3, 17), {}, id="two-hours-left"),
        pytest.param(at(4, 9, 30), {}, id="half-an-hour-left"),
    ],
)
def test_a_second_step_is_reminded_from_when_it_began(
    second_began: datetime, moments: dict[str, datetime]
):
    assert dict(reminder_times(second_began, ENDS, SG)) == moments


def test_no_step_gets_two_at_once_or_one_outside_its_wait_or_outside_working_hours():
    """A second step that begins at each quarter of an hour of the wait, with each choice of
    Remind after."""
    for after in (timedelta(hours=2), timedelta(hours=4), timedelta(hours=9)):
        began = SENT
        while began < ENDS:
            times = [when for _, when in reminder_times(began, ENDS, SG, after)]
            assert times == sorted(set(times))
            assert all(began < when < ENDS for when in times)
            assert all(in_working_hours(when, SG) for when in times)
            began += timedelta(minutes=15)


def test_the_last_one_still_goes_when_the_first_would_come_at_the_end_or_after():
    late = at(3, 12)
    assert dict(reminder_times(late, ENDS, SG, timedelta(hours=9))) == {"last": at(3, 15)}


def test_a_step_that_begins_at_night_with_four_working_hours_left_gets_none():
    assert dict(reminder_times(at(3, 20), at(4, 13), SG)) == {}


def test_a_clock_change_moves_nothing():
    """London puts its clocks back on Sunday 25 October 2026."""
    london = ZoneInfo("Europe/London")
    sent = datetime(2026, 10, 23, 16, tzinfo=london)
    ends = after_working_time(sent, EXPIRES_AFTER, london)
    assert dict(reminder_times(sent, ends, london)) == {
        "first": datetime(2026, 10, 26, 11, tzinfo=london),
        "last": datetime(2026, 10, 27, 12, tzinfo=london),
    }


@pytest.mark.parametrize(
    ("end", "start"),
    [
        pytest.param(at(3, 14), at(3, 10), id="same-day"),
        pytest.param(at(3, 13), at(3, 9), id="from-the-morning-s-first-minute"),
        pytest.param(at(3, 10), at(2, 15), id="over-the-night"),
        pytest.param(at(9, 10), at(6, 15), id="over-the-weekend"),
        pytest.param(at(3, 18), at(3, 14), id="ends-at-six"),
        pytest.param(at(3, 9), at(2, 14), id="ends-at-nine"),
        pytest.param(at(8, 12), at(6, 14), id="ends-on-sunday"),
    ],
)
def test_a_wait_counted_back_counts_working_hours_only(end: datetime, start: datetime):
    assert before_working_time(end, timedelta(hours=4), SG) == start


@pytest.mark.parametrize(
    ("when", "working"),
    [(at(2, 9), True), (at(2, 17, 59), True), (at(2, 18), False), (at(2, 8, 59), False)]
    + [(at(7, 12), False), (at(8, 12), False)],
)
def test_working_hours_are_monday_to_friday_nine_to_six(when: datetime, working: bool):
    assert in_working_hours(when, SG) is working
