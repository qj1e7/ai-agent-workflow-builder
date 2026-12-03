"""A schedule's name never holds its time (walkthrough 2, 3 Dec 2026). The time is the run time
setting, which a person can change in the chat or in n8n, and a name such as "Every Monday 9am"
would outlive it in n8n and on every step line. So, as the chat-first sketch names a schedule
"Every Monday", code names one the model named with a time in it for its day alone.

Pure."""

import re
from collections.abc import Mapping, Sequence
from typing import Any, Final, cast

from agent_runtime.contract import PlanBlock, PlanSetting, PlanWire, WorkflowPlan

SCHEDULE_TYPE: Final = "n8n-nodes-base.scheduleTrigger"
ON_A_SCHEDULE: Final = "On a schedule"
"""The name of a schedule whose day is still to be asked."""
DAY_NAMES: Final[Mapping[str, str]] = {
    "every_day": "Every day",
    "weekdays": "Every weekday",
    "monday": "Every Monday",
    "tuesday": "Every Tuesday",
    "wednesday": "Every Wednesday",
    "thursday": "Every Thursday",
    "friday": "Every Friday",
    "saturday": "Every Saturday",
    "sunday": "Every Sunday",
}
_A_TIME: Final = re.compile(r"\d")
"""A digit: the hour or the minute of "9am", "5pm" or "08:00". A day's name holds none."""

type Named = tuple[list[PlanBlock], list[PlanWire], list[PlanSetting]]


def named_for_its_day(
    blocks: Sequence[PlanBlock],
    wires: Sequence[PlanWire],
    settings: Sequence[PlanSetting],
    current: WorkflowPlan | None,
) -> Named:
    """The plan with each schedule the model named for a time named for its day, from its run
    time setting, and its wires, its settings' places and every expression that reads it
    following. A name the plan being changed already had is kept, so an edit or a fix renames
    nothing a person already saw."""
    had = {block.name for block in current.blocks} if current is not None else set[str]()
    taken = {block.name for block in blocks}
    renamed: dict[str, str] = {}
    for block in blocks:
        if block.type != SCHEDULE_TYPE or not _A_TIME.search(block.name) or block.name in had:
            continue
        day = _day_of(block.name, settings)
        free = [
            n for n in (DAY_NAMES.get(day or "", ON_A_SCHEDULE), ON_A_SCHEDULE) if n not in taken
        ]
        if free:
            renamed[block.name] = free[0]
            taken.add(free[0])
    if not renamed:
        return list(blocks), list(wires), list(settings)
    return (
        [
            block.model_copy(
                update={
                    "name": renamed.get(block.name, block.name),
                    "parameters": _reading(block.parameters, renamed),
                }
            )
            for block in blocks
        ],
        [
            wire.model_copy(
                update={
                    "from_block": renamed.get(wire.from_block, wire.from_block),
                    "to_block": renamed.get(wire.to_block, wire.to_block),
                }
            )
            for wire in wires
        ],
        [
            setting.model_copy(
                update={
                    "fills": [
                        place.model_copy(update={"block": renamed.get(place.block, place.block)})
                        for place in setting.fills
                    ]
                }
            )
            for setting in settings
        ],
    )


def _day_of(name: str, settings: Sequence[PlanSetting]) -> str | None:
    """The day of the run time setting that fills the schedule, as "monday", or None while no day
    is known."""
    for setting in settings:
        if setting.kind == "run_time" and any(place.block == name for place in setting.fills):
            return (setting.value or "").partition(" ")[0] or None
    return None


def _reading(value: Any, renamed: Mapping[str, str]) -> Any:
    """The value with each expression that reads a renamed block, as $('Every Monday 9am'),
    reading it by its new name."""
    if isinstance(value, str):
        for old, new in renamed.items():
            for quote in ("'", '"'):
                value = value.replace(f"$({quote}{old}{quote})", f"$({quote}{new}{quote})")
        return value
    if isinstance(value, dict):
        held = cast(dict[str, Any], value)
        return {key: _reading(inner, renamed) for key, inner in held.items()}
    if isinstance(value, list):
        return [_reading(inner, renamed) for inner in cast(list[Any], value)]
    return value
