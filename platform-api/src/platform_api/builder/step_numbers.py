"""The number of records above which a draft's Ask an Approver step asks, as a setting a person
sets: every time, or only above N (ADR 0070, section 5).

The step's own parameter holds the number, and the draft's sources say who gave it, under the
step's name. Code decides what a new draft starts with, never the drafter: a number the person's
words say, else the team's usual number as a guess, and only where a count can be trusted. A step
that guards our own proposed changes asks on every run, so it gets none (ADR 0061, section 6).

Pure."""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from platform_api.builder.ask_words import asks_every_time
from platform_api.builder.drafted_settings import (
    ASK_ABOVE_PREFIX,
    EVERY_TIME_VALUE,
    SettingNow,
    Source,
    Sources,
)
from platform_api.orchestration import (
    ASK_ABOVE,
    TYPE_OF,
    EveryTime,
    NotCounted,
    Unreadable,
    WorkflowPlan,
    asked_before_writes,
    guarded_by_asks,
    number_of,
)
from platform_api.shared import UserId

type Written = int | None | Literal["unreadable"]

_COUNTED: Final = (
    r"(?:record|item|ticket|issue|change|account|incident|row|message|card|task|user)s?|people"
)
ABOVE_IN_WORDS: Final = re.compile(
    rf"\b(?:above|over|more than)\s+(\d{{1,3}})(?=\s+(?:{_COUNTED})\b|\s*[.,;)]|\s*$)",
    re.IGNORECASE,
)
"""A number of records in a person's words. Only these count: any other number there, such as 90
days, is never read as one."""
EVERY_TIME_IN_WORDS: Final = re.compile(
    r"\balways\s+(?:ask|get|need|wait)|\b(?:ask|approv)\w*\b[^.\n]{0,60}"
    r"\b(?:every|each)\s+(?:time|run)\b",
    re.IGNORECASE,
)
"""Words that ask for an approval on every run."""


@dataclass(frozen=True)
class Step:
    """One enabled Ask an Approver step of a laid-out draft."""

    name: str
    written: Written
    uncounted: NotCounted | None
    """Why a count can't be trusted here, whatever the number. None where one would count."""
    ours: bool
    """It guards a change of our own blocks."""

    @property
    def takes_a_number(self) -> bool:
        return self.uncounted is None and not self.ours


def number_id(step: str) -> str:
    return f"{ASK_ABOVE_PREFIX}{step}"


def steps_of(document: Mapping[str, Any]) -> tuple[Step, ...]:
    """Each step, with whether a number would count there. The engine's own reading answers it,
    asked of the same document with a number on every step."""
    written: dict[str, Written] = {}
    nodes: list[Mapping[str, Any]] = []
    for node in cast(Sequence[Mapping[str, Any]], document.get("nodes") or ()):
        if node.get("type") == TYPE_OF["ask"]:
            parameters = cast(Mapping[str, Any], node.get("parameters") or {})
            written[str(node.get("name"))] = number_of(parameters)
            node = {**node, "parameters": {**parameters, ASK_ABOVE: 1}}
        nodes.append(node)
    asked = {**document, "nodes": nodes}
    try:
        guarded = guarded_by_asks(asked)
        ours = {write.block for write in asked_before_writes(asked) if write.ours}
    except Unreadable:
        return ()
    return tuple(
        Step(
            g.ask,
            written[g.ask],
            g.when.because if isinstance(g.when, EveryTime) else None,
            g.after_a_proposal or not ours.isdisjoint(g.blocks),
        )
        for g in guarded
    )


def number_settings(document: Mapping[str, Any], sources: Sources) -> tuple[SettingNow, ...]:
    """The setting of each step. A step that guards our own proposed changes has none, unless the
    person's words or n8n gave it a number, which is shown so it can be taken away."""
    return tuple(
        _setting(step, sources.get(number_id(step.name)))
        for step in steps_of(document)
        if not step.ours or step.written is not None
    )


def _setting(step: Step, given: Source | None) -> SettingNow:
    number = step.written if isinstance(step.written, int) and step.uncounted is None else None
    value = EVERY_TIME_VALUE if number is None else str(number)
    source = given if given is not None and given.value == value else None
    guessed = source is not None and source.how == "default"
    return SettingNow(
        number_id(step.name),
        "ask_above",
        "Approval step",
        value,
        "guessed" if guessed else "filled",
        source if step.uncounted is None else None,
        step.name,
        always_asks=None if step.uncounted is None else asks_every_time(step.uncounted),
    )


def with_number(plan: WorkflowPlan, step: str, value: str) -> WorkflowPlan:
    """The plan with the step's setting: a number, or every time, which leaves none written."""
    blocks = [
        block.model_copy(
            update={
                "parameters": {k: v for k, v in block.parameters.items() if k != ASK_ABOVE}
                | ({} if value == EVERY_TIME_VALUE else {ASK_ABOVE: int(value)})
            }
        )
        if block.name == step
        else block
        for block in plan.blocks
    ]
    return plan.model_copy(update={"blocks": blocks})


def numbers_at_the_start(
    plan: WorkflowPlan,
    sources: Sources,
    steps: Sequence[Step],
    before: WorkflowPlan | None,
    words: str,
    usual: int | None,
    by: UserId | None,
) -> tuple[WorkflowPlan, dict[str, Source]]:
    """The plan a drafter gave, with each step's number as code sets it, and who gave it. `before`
    is the draft's plan until now, whose steps keep what they had, `words` what this plan was
    drafted from, and `usual` the team's usual number, if it keeps one."""
    earlier = {} if before is None else _written(before)
    said = {int(number) for number in ABOVE_IN_WORDS.findall(words)}
    every = EVERY_TIME_IN_WORDS.search(words) is not None
    kept = _others(sources)
    for step in steps:
        if step.written == "unreadable":
            continue
        was = _same_step(step.name, earlier, [s.name for s in steps])
        given = None if was is None else sources.get(number_id(was))
        if step.written is not None and step.written in said:
            given = Source(str(step.written), "words", by)
        elif every and not step.ours:
            given = Source(EVERY_TIME_VALUE, "words", by)
        elif was is None:
            fits = usual is not None and step.takes_a_number
            given = Source(str(usual), "default", None) if fits else None
        else:
            # The drafter may take a number away, which asks more often, and never gives one.
            number = earlier[was] if step.written is not None and step.takes_a_number else None
            if number is None or number == "unreadable":
                given = given if given is not None and given.value == EVERY_TIME_VALUE else None
            elif given is None or given.value != str(number):
                plan = with_number(plan, step.name, str(number))
                continue
        plan = with_number(plan, step.name, EVERY_TIME_VALUE if given is None else given.value)
        if given is not None:
            kept[number_id(step.name)] = given
    return plan, kept


def numbers_read_back(
    before: WorkflowPlan, plan: WorkflowPlan, sources: Sources, by: UserId | None
) -> dict[str, Source]:
    """The sources of a plan read back from n8n. A number set, moved or taken away there is the
    person's own, and one they left as it was keeps who gave it, a guess included."""
    was = _written(before)
    kept = _others(sources)
    for step, number in _written(plan).items():
        key = number_id(step)
        if was.get(step) == number:
            if key in sources:
                kept[key] = sources[key]
        elif number != "unreadable":
            value = EVERY_TIME_VALUE if number is None else str(number)
            kept[key] = Source(value, "n8n", by)
    return kept


def _written(plan: WorkflowPlan) -> dict[str, Written]:
    return {b.name: number_of(b.parameters) for b in plan.blocks if b.type == TYPE_OF["ask"]}


def _others(sources: Sources) -> dict[str, Source]:
    return {k: s for k, s in sources.items() if not k.startswith(ASK_ABOVE_PREFIX)}


def _same_step(name: str, earlier: Collection[str], now: Sequence[str]) -> str | None:
    """The earlier plan's step this one is: by name, or the one step each plan has."""
    if name in earlier:
        return name
    return next(iter(earlier)) if len(earlier) == 1 and len(now) == 1 else None
