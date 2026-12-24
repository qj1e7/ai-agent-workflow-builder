"""Repeat the schedule checks locally from agent-runtime with python -m pytest -qs <this file>."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Never

from agent_runtime.answers import direct_correction
from agent_runtime.composed import Composed
from agent_runtime.contract import (
    Answered,
    CurrentPlan,
    FreeReplyAnswer,
    SetupCardAnswer,
)
from agent_runtime.conversation import conversation_turn
from agent_runtime.task_state import task_state
from tests.test_conversation import PLAN, SUMMARY, turn
from tests.test_relative_schedule import _at


def _unexpected_read(*_args: object) -> Never:
    raise AssertionError("This timing change should not need the model")


def _check(
    plan: CurrentPlan, words: str, old: str = "", new: str = "", reason: str = ""
) -> None:
    request = turn(words, plan)
    result = conversation_turn(request, _unexpected_read)
    if isinstance(result, Composed):
        result = direct_correction(request, result)
    case = (plan.rows[0].text, words)
    assert isinstance(result, Answered) and not result.asks_for_a_task, case
    if not new:
        reply = result.answer
        assert isinstance(reply, FreeReplyAnswer) and reply.context == "plan", case
        assert not result.changed and not result.request, case
        if reason:
            assert reason in reply.text and not reply.choices, (case, reply)
        return
    card = result.answer
    assert isinstance(card, SetupCardAnswer) and not card.also, case
    assert result.changed == ["schedule"], case
    assert result.request == plan.request.replace(old, new), case
    assert card.rows[0].text == plan.rows[0].text.replace(old, new), case
    assert card.rows[1:] == plan.rows[1:] and card.name == plan.name, case
    assert card.ask_before_writes == plan.ask_before_writes, case
    assert [item.text for item in card.constraints] == plan.restrictions, case
    assert any(item.note for item in card.constraints) == plan.conflict, case


def test_all_scheduled_minutes() -> None:
    """Use independent date arithmetic for the expected answer, including rejected edits."""
    units = {
        1: "a minute",
        3: "three minutes",
        15: "a quarter of an hour",
        30: "half an hour",
        45: "forty-five minutes",
        60: "an hour",
    }
    counts: Counter[str] = Counter()
    monday = datetime(2026, 12, 21, tzinfo=timezone(timedelta(hours=8)))
    with task_state(True):
        for minute in range(0, 24 * 60, 5):
            start = monday + timedelta(minutes=minute)
            old = start.strftime("%H:%M")
            plan = _at(old)
            for amount, unit in units.items():
                for sign, direction in [(-1, "earlier"), (1, "later")]:
                    words = f"Move it {unit} {direction}."
                    wanted = start + timedelta(minutes=sign * amount)
                    if wanted.date() != start.date():
                        _check(plan, words, reason="midnight")
                        counts["day change"] += 1
                    elif wanted.minute % 5:
                        _check(plan, words, reason="five-minute")
                        counts["invalid interval"] += 1
                    else:
                        _check(plan, words, old, wanted.strftime("%H:%M"))
                        counts["valid"] += 1
    assert sum(counts.values()) == 3456
    print(dict(counts))


def test_comparisons_and_extra_instructions() -> None:
    with task_state(True):
        for hour in range(24):
            old = f"{hour:02d}:00"
            plan = _at(old)
            half = "am" if hour < 12 else "pm"
            same = f"{hour % 12 or 12} {half}"
            new = f"{(hour + 1) % 24:02d}:15"
            _check(plan, f"{new} instead of {same}.", old, new)
            _check(plan, f"{new} instead of {(hour + 12) % 24:02d}:00.")
        for plan in (PLAN, SUMMARY):
            for opening in (
                "Move it half an hour later",
                "45 minutes earlier",
                "Friday, not Monday",
                "Change it from 9 am to 10 am",
                "Make it manual",
                "No schedule",
            ):
                for other in (
                    "and post it in Teams",
                    "and turn off approvals",
                    "or Saturday",
                    "and skip review",
                    "unless the result is empty",
                    "but keep the existing schedule",
                    "if I say yes",
                    "and delete the ticket",
                ):
                    _check(plan, f"{opening} {other}.")
    print("24 equivalent clocks, 24 stale comparisons and 96 mixed instructions")
