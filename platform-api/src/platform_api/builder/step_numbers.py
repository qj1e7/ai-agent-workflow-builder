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

from platform_api.builder.ask_words import asks_every_time, typed_number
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

_ABOVE: Final = (
    r"(?:above|over|more\s+than)\s+(\d{1,3})(?:\s+(?:(?:record|item|ticket|issue|change|account|"
    r"incident|row|message|card|task|user)s?|people))?"
)
_ENDS: Final = (
    r"(?=\s*$|\s+(?:and(?!\s+(?:above|over|more))|before|instead|now|change|would\s+change|at\s+once|"
    r"in\s+(?:a|one|the|each)\s+run)\b)"
)
"""What may follow the number. More words, such as "messages in a channel", could make it a
number of something else."""
_WHEN: Final = (
    r"(?:\s+(?:it|only|just|is|needed|required|if|when|whenever|for|there|are|a|the|run|has|holds|"
    r"finds))*\s+"
)
_APPROVALS: Final = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        # "ask an Approver only above 20 records", "with approval for more than 20 tickets"
        r"\b(?:ask(?:s|ing)?\s+(?:(?:for|an?|the|any|one|two|2|both|my|our|of)\s+)*approv(?:ers?|al)|"
        rf"approv(?:als?|es?))\b{_WHEN}{_ABOVE}{_ENDS}",
        # "ask Bob only above 20 records". "Ask Jira if there are more than 20" may be a question.
        r"\bask(?:s|ing)?(?:\s+(?-i:[A-Z])\w*){0,2}"
        rf"(?:\s+(?:only|just)(?:\s+(?:if|when)\s+there\s+are)?)?\s+{_ABOVE}{_ENDS}",
        # "above 20 records ask an Approver", "more than 20 tickets need approval"
        rf"^\s*(?:(?:and|only|if|when|for|anything|there|are)\s+)*{_ABOVE}"
        r"\s+(?:(?:needs?|must|should|gets?|an?|the|any|have|has|waits?|for)\s+)*(?:ask|approv)",
    )
)
"""A clause about the approval that says above how many records it asks. Only these count. Any
other number in a person's words, such as 90 days or channels with more than 90 messages, is
about something else."""
_CLAUSE: Final = re.compile(
    r"[;:!?()\n]|\.(?=\s|$)|,(?!\d|\s*(?:(?:or|and)\s+)?(?:above|over|more)\b)", re.IGNORECASE
)
_EVERY_TIME: Final = re.compile(
    r"\balways\s+(?:ask|approv|(?:get|need|want|wait|require|have|be)\w*\s+(?:\w+\s+){0,3}"
    r"(?:approv|ask|yes\b))"
    r"|\b(?:ask|approv)\w*\b[^.\n]{0,60}\b(?:every|each)\s+(?:time|run)\b"
    r"|\bapprov(?:al|e|es)\s+(?:(?:for|of)\s+)?(?:every|each|all)\b",
    re.IGNORECASE,
)
_EACH_TIME_FIRST: Final = re.compile(
    r"\b(?:every|each)\s+(?:time|run)\b[^.\n]{0,60}\b(?:ask|approv)", re.IGNORECASE
)


def asked_in(words: str) -> str | None:
    """When a person's words say to ask, as a setting's value: every time, which wins over any
    number there, or above the one number their words give the approval."""
    if _EVERY_TIME.search(words):
        return EVERY_TIME_VALUE
    numbers = {
        int(found.group(1))
        for clause in _CLAUSE.split(words)
        for approval in _APPROVALS
        for found in approval.finditer(clause)
    }
    if numbers == {0} or (not numbers and _EACH_TIME_FIRST.search(words)):
        return EVERY_TIME_VALUE
    number = next(iter(numbers)) if len(numbers) == 1 else None
    return None if number is None or typed_number(str(number)) is None else str(number)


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
    names = [step.name for step in steps]
    all_still_here = all(name in names for name in earlier)
    said = asked_in(words)
    kept = _others(sources)
    for step in steps:
        if step.written == "unreadable":
            continue
        was = _same_step(step.name, earlier, names)
        given = None if was is None else sources.get(number_id(was))
        number: Written = None
        if said == EVERY_TIME_VALUE:
            given = None if step.ours else Source(said, "words", by)
        elif said is not None and (
            step.written == int(said) or (len(steps) == 1 and step.uncounted is None)
        ):
            number, given = int(said), Source(said, "words", by)
        elif was is not None:
            number = _kept(step, earlier[was], given)
        elif usual is not None and step.takes_a_number and all_still_here:
            # With an earlier step gone, this may be that one renamed, and not a new one.
            number, given = usual, Source(str(usual), "default", None)
        value = EVERY_TIME_VALUE if number is None else str(number)
        plan = with_number(plan, step.name, value)
        if given is not None and given.value == value:
            kept[number_id(step.name)] = given
    return plan, kept


def _kept(step: Step, number: Written, given: Source | None) -> int | None:
    """The number a step goes on with through a change in the chat that says nothing of it. One
    the person chose stays. The drafter may take a guess away, which asks more often, and never
    gives one. A guess never stays on a step that guards our own changes."""
    if not isinstance(number, int) or step.uncounted is not None:
        return None
    guessed = given is not None and given.how == "default"
    return None if guessed and (step.written is None or step.ours) else number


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
