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

_A_NUMBER: Final = re.compile(
    r"(?<!\w)(?<!\d[.,:/-])(?<![a-z]-)(\d{1,3})(?!\w|[.,:]\d|\s*[ap]\.?m\b|\s+approvers?\b)",
    re.IGNORECASE,
)
"""A whole number that stands alone, and is no part of a time, a date or a name such as MOCK-12,
and not how many Approvers there are."""
_A_LIMIT: Final = re.compile(
    r"\b(?:above|over|more|at\s+least|exceed\w*|beyond|greater|limit|threshold)\b", re.IGNORECASE
)
"""Words that may set a number code can't read, such as "above a dozen"."""
_A_NUMBER_AS_A_LIMIT: Final = re.compile(
    r"\b(?:above|over|more\s+than|greater\s+than|at\s+least|exceed(?:s|ing)?|beyond)\s+(\d{1,3})"
    r"(?!\w|[.,:]\d|\s*(?:[ap]\.?m|minutes?|hours?|days?|weeks?|months?|years?)\b)",
    re.IGNORECASE,
)
"""A number the words put as a limit, such as "above 50 tickets", and not a time, such as "over 30
days". The question offers it first, since it is the likeliest to be the approval's."""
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
    # "Always ask" wins over a stray number, such as "untouched for 30 days", but not over one put
    # as a limit, such as "more than 50 tickets", which the person may have meant for the step.
    if _EVERY_TIME.search(words) and _AN_APPROVAL.search(words) and not _limits(words):
        return None, None if step.ours else Source(EVERY_TIME_VALUE, "words", by)
    if (possible := _possible_numbers(words, step.written)) is not None:
        other = number if number is not None else None if step.ours else usual
        return None, _question((*possible, *(() if other is None else (other,))), by)
    if had is not None and number is not None and (given is None or given.value != str(number)):
        # Nobody is named for it, as in a draft from before or after a fix lowered it.
        return None, _question((number,), by)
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


def _limits(words: str) -> list[int]:
    """The numbers the words put as a limit, in their order, each one a number that stands alone."""
    alone = {int(number) for number in _A_NUMBER.findall(words)}
    return [n for n in map(int, _A_NUMBER_AS_A_LIMIT.findall(words)) if n in alone]


def _possible_numbers(words: str, drafted: Written) -> tuple[int, ...] | None:
    """The numbers in the words that may be the approval's, or None where none may be: first those
    put as a limit, then the one the drafter read there, then the rest in their order. Empty where
    there may be one, and none of them can be offered."""
    numbers = [int(number) for number in _A_NUMBER.findall(words)]
    read = [number for number in numbers if number == drafted]
    about_approval = _AN_APPROVAL.search(words) is not None
    if not read and not (about_approval and (numbers or _A_LIMIT.search(words))):
        return None
    limits = _limits(words) if about_approval else []
    possible = dict.fromkeys((*limits, *read, *(numbers if about_approval else ())))
    return tuple(n for n in possible if typed_number(str(n)) is not None)[:MOST_OFFERED]


def _question(offers: Sequence[int], by: UserId | None) -> Source | None:
    """None where there is nothing to choose: a step before our own changes asks every time."""
    if not offers:
        return None
    return Source(EVERY_TIME_VALUE, "words", by, offers=tuple(dict.fromkeys(offers)))


def numbers_read_back(
    before: WorkflowPlan,
    plan: WorkflowPlan,
    sources: Sources,
    by: UserId | None,
    steps: Sequence[Step],
) -> dict[str, Source]:
    """The sources of a plan read back from n8n, whose steps are `steps`. A number set, moved or
    taken away there is the person's own, and one they left as it was keeps who gave it, a guess
    included. The usual number has no giver on a step that now guards our own changes."""
    earlier, now = _written(before), _written(plan)
    ours = {step.name for step in steps if step.ours}
    given = {name: sources.get(number_id(name)) for name in earlier}
    guesses = {earlier[name]: source for name, source in given.items() if _is_a_guess(source)}
    kept = _others(sources)
    for step, number in now.items():
        if step in earlier:
            same = earlier[step] == number
            source = given[step] if same else _set_in_n8n(number, by)
        elif number in guesses:
            # A copy of the step, or that step renamed: nobody chose the number for it.
            source = guesses[number]
        else:
            gone = (name for name, had in earlier.items() if name not in now and had == number)
            was = next(gone, None)
            new = None if number is None else _set_in_n8n(number, by)
            source = new if was is None else given[was]
        if source is not None and not (step in ours and _is_a_guess(source)):
            kept[number_id(step)] = source
    return kept


def _is_a_guess(source: Source | None) -> bool:
    return source is not None and source.how == "default"


def _set_in_n8n(number: Written, by: UserId | None) -> Source | None:
    if number == "unreadable":
        return None
    return Source(EVERY_TIME_VALUE if number is None else str(number), "n8n", by)


def without_usual_numbers(
    plan: WorkflowPlan, sources: Sources, steps: Sequence[Step]
) -> WorkflowPlan:
    """The plan read back, with no number on a step that guards our own changes unless a person
    gave it one (ADR 0061, section 6)."""
    for step in steps:
        if step.ours and number_id(step.name) not in sources:
            plan = with_number(plan, step.name, EVERY_TIME_VALUE)
    return plan


def _written(plan: WorkflowPlan) -> dict[str, Written]:
    return {b.name: number_of(b.parameters) for b in plan.blocks if b.type == TYPE_OF["ask"]}


def _others(sources: Sources) -> dict[str, Source]:
    return {k: s for k, s in sources.items() if not k.startswith(ASK_ABOVE_PREFIX)}


def _same_step(name: str, earlier: Collection[str], now: Sequence[str]) -> str | None:
    """The earlier plan's step this one is: by name, or the one step each plan has."""
    if name in earlier:
        return name
    return next(iter(earlier)) if len(earlier) == 1 and len(now) == 1 else None
