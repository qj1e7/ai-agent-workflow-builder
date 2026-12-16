"""The number of records above which a draft's Ask an Approver step asks, as a setting a person
sets: every time, or only above N (ADR 0070, section 5).

The step's own parameter holds the number, and the draft's sources say who gave it, under the
step's name. Only a person's press or typing, n8n's editor, and the team's usual number on a step
that is really new put one there. A person's words and the drafter never do: they can only lead to
every time, or to the card's question. A step that guards our own proposed changes starts with
none (ADR 0061, section 6).

Pure."""

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal, cast

from platform_api.builder.ask_words import asks_every_time, typed_number
from platform_api.builder.drafted_settings import (
    ASK_ABOVE_PREFIX,
    EVERY_TIME_VALUE,
    Mark,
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

_SPELLED: Final[Mapping[str, int]] = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "dozen": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "hundred": 100,
}  # fmt: skip
_A_NUMBER: Final = re.compile(
    rf"(?<!\w)(?<!\d[.,:/-])(?<![a-z]-)(\d{{1,3}}|{'|'.join(_SPELLED)})"
    r"(?!\w|[.,:]\d|\s*[ap]\.?m\b|\s+(?:approver|people)s?\b)",
    re.IGNORECASE,
)
"""A whole number that stands alone, and is no part of a time, a date or a name such as MOCK-12,
and not how many Approvers there are."""
_AN_APPROVAL: Final = re.compile(
    r"\b(?:ask|approv|agree|authori[sz]|confirm|permission|review|sign(?:s|ed|ing)?[\s-]*off"
    r"|go[\s-]?ahead|check(?:s|ed|ing)?\s+with|(?:yes|ok|okay)\b)",
    re.IGNORECASE,
)
"""Read loosely, since a wrong guess costs one question and a missed one could cost an approval."""
_EVERY_TIME: Final = re.compile(
    r"\balways\b|\b(?:every|each)\s+(?:time|run)\b"
    r"|\bapprov\w*\s+(?:(?:for|of)\s+)?(?:every|each|all)\b",
    re.IGNORECASE,
)
MOST_OFFERED: Final = 2
"""The most numbers from the words that the question offers."""


@dataclass(frozen=True)
class Step:
    """One enabled Ask an Approver step of a laid-out draft."""

    name: str
    written: Written
    uncounted: NotCounted | None
    """Why a count can't be trusted here, whatever the number. None where one would count."""
    ours: bool
    """It guards a change of our own blocks."""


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
    """The setting of each step. One that guards our own proposed changes has none, unless it has
    a number, which is shown so it can be taken away, or a question to answer."""
    settings = ((s, _setting(s, sources.get(number_id(s.name)))) for s in steps_of(document))
    return tuple(
        setting
        for step, setting in settings
        if not step.ours or step.written is not None or setting.mark == "needed"
    )


def _setting(step: Step, given: Source | None) -> SettingNow:
    if step.uncounted is not None:
        return _row(step, EVERY_TIME_VALUE, always_asks=asks_every_time(step.uncounted))
    value = str(step.written) if isinstance(step.written, int) else EVERY_TIME_VALUE
    source = given if given is not None and given.value == value else None
    if source is not None and source.offers:
        return _row(step, None, "needed", offers=source.offers)
    guessed = source is not None and source.how == "default"
    return _row(step, value, "guessed" if guessed else "filled", source)


def _row(
    step: Step,
    value: str | None,
    mark: Mark = "filled",
    source: Source | None = None,
    *,
    always_asks: str | None = None,
    offers: tuple[int, ...] = (),
) -> SettingNow:
    return SettingNow(
        number_id(step.name),
        "ask_above",
        "Approval step",
        value,
        mark,
        source,
        step.name,
        always_asks=always_asks,
        offers=offers,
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
    is the draft's plan until now, `words` what this plan was drafted from, and `usual` the team's
    usual number, if it keeps one."""
    earlier = {} if before is None else _written(before)
    names = list(_written(plan))
    # With an earlier step gone, a step of another name may be that one renamed, and not new.
    all_still_here = all(name in names for name in earlier)
    kept = _others(sources)
    for name in names:
        plan = with_number(plan, name, EVERY_TIME_VALUE)
    for step in steps:
        was = _same_step(step.name, earlier, names)
        had = None if was is None else (earlier[was], sources.get(number_id(was)))
        number, source = _number_for(step, had, words, usual, all_still_here, by)
        value = EVERY_TIME_VALUE if number is None else str(number)
        plan = with_number(plan, step.name, value)
        if source is not None and source.value == value:
            kept[number_id(step.name)] = source
    return plan, kept


def _number_for(
    step: Step,
    had: tuple[Written, Source | None] | None,
    words: str,
    usual: int | None,
    all_still_here: bool,
    by: UserId | None,
) -> tuple[int | None, Source | None]:
    """The number the step has now, and who gave it. The first rule that fits decides. `had` is
    what it had in the earlier plan, or None for a step that plan had none like."""
    number, given = had or (None, None)
    if not isinstance(number, int) or (step.ours and given is not None and given.how == "default"):
        number = None
    if step.uncounted is not None:
        return None, None
    if (possible := _possible_numbers(words, step.written)) is not None:
        other = number if number is not None else None if step.ours else usual
        return None, _question((*possible, *(() if other is None else (other,))), by)
    if _EVERY_TIME.search(words) and _AN_APPROVAL.search(words):
        return None, None if step.ours else Source(EVERY_TIME_VALUE, "words", by)
    if had is None:
        if usual is None or step.ours or not all_still_here:
            return None, None
        number, given = usual, Source(str(usual), "default", None)
        if step.written is None:
            return number, given
    if number is not None and step.written != number:
        # The drafter may have read in the words what code didn't.
        return None, _question((number,), by)
    return number, given


def _possible_numbers(words: str, drafted: Written) -> tuple[int, ...] | None:
    """The numbers in the words that may be the approval's, the one the drafter read there first,
    or None where none may be. One that no step can have, such as 0, leaves nothing to offer."""
    numbers = [_SPELLED.get(n.lower()) or int(n) for n in _A_NUMBER.findall(words)]
    read = [n for n in numbers if n == drafted]
    possible = (*read, *(numbers if _AN_APPROVAL.search(words) else ()))
    if not possible:
        return None
    offered = (n for n in dict.fromkeys(possible) if typed_number(str(n)) is not None)
    return tuple(offered)[:MOST_OFFERED]


def _question(offers: Sequence[int], by: UserId | None) -> Source | None:
    """None where there is nothing to choose: a step before our own changes asks every time."""
    if not offers:
        return None
    return Source(EVERY_TIME_VALUE, "words", by, offers=tuple(dict.fromkeys(offers)))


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
